"""Asks the deployed gateway real questions, which real Gemini models answer. Nothing here is simulated.

It uses the public visitor key, so the limits of that key apply: 10 requests a minute and a monthly budget
that all visitors share. Every task has a known answer (evals/datasets/routing-v1.jsonl), so the answers are
graded by the same code as the simulated ones. Each task is asked once and never repeated, also when it fails.

Run: python bench/real.py --max-usd 0.25    (about 7 minutes, costs money)
"""
import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from evals import dataset  # noqa: E402
from evals.grading import grade  # noqa: E402

GATEWAY = "https://llm-gateway-demo-vu6u.onrender.com"
THINKING = 1000   # room for models that think before they answer
PAUSE_S = 6.5     # 10 requests a minute
GIVE_UP = 5       # failures in a row


def ask(client, task):
    began = time.monotonic()
    row = {"id": task.id, "category": task.category}
    try:
        r = client.post("/v1/chat/completions", json={"model": "smart", "messages": [{"role": "user", "content": task.input}],
                                                      "max_tokens": task.max_tokens + THINKING})
    except httpx.HTTPError as e:
        return {**row, "status": 0, "error": type(e).__name__, "cost_usd": 0, "ms": round((time.monotonic() - began) * 1000)}
    row |= {"status": r.status_code, "ms": round((time.monotonic() - began) * 1000)}
    data = r.json() if "json" in r.headers.get("content-type", "") else {}
    if r.status_code != 200:
        return {**row, "error": data.get("error", {}).get("code"), "path": [f"{a['target']}={a['outcome']}" for a in data.get("error", {}).get("attempts", [])], "cost_usd": 0}
    answer = data["choices"][0]["message"]["content"] or ""
    return {**row, "model": data["model"], "path": r.headers["x-gateway-path"].split(", "), "cost_usd": data["gateway"]["cost_usd"],
            "usage": data["usage"], "answer": answer, "right": grade(task, answer)}


def summary(rows):
    fine = [r for r in rows if r["status"] == 200]
    times = sorted(r["ms"] for r in fine)
    first = Counter(r["path"][0].split("=")[0] for r in fine)
    return {
        "asked": len(rows), "answered": len(fine), "right": sum(r["right"] for r in fine),
        "p50_ms": round(statistics.median(times)) if times else None,
        "p95_ms": times[max(0, -(-95 * len(times) // 100) - 1)] if times else None,
        "needed_a_second_model": sum(len(r["path"]) > 1 for r in fine),
        "first_model": dict(first), "answered_by": dict(Counter(r["model"] for r in fine)),
        "failures": dict(Counter(str(r["error"] or r["status"]) for r in rows if r["status"] != 200)),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--max-usd", type=float, required=True)
    p.add_argument("--tasks", type=int, default=60)
    p.add_argument("--url", default=GATEWAY)
    p.add_argument("--out", default=str(ROOT / "bench/real.json"))
    a = p.parse_args()
    tasks = [t for t in dataset.load().tasks if t.method != "human"][:a.tasks]
    rows, failed = [], 0
    with httpx.Client(base_url=a.url, timeout=90, headers={"authorization": "Bearer demo-visitor", "cache-control": "no-cache"}) as client:
        for _ in range(30):  # the free server sleeps when nobody uses it
            try:
                if client.get("/readyz").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(5)
        for task in tasks:
            began = time.monotonic()
            rows.append(ask(client, task))
            failed = 0 if rows[-1]["status"] == 200 else failed + 1
            print(json.dumps({k: v for k, v in rows[-1].items() if k != "answer"}), flush=True)
            if failed >= GIVE_UP or sum(r["cost_usd"] for r in rows) >= a.max_usd:
                break
            time.sleep(max(0, PAUSE_S - (time.monotonic() - began)))
    result = {"kind": "real", "date": time.strftime("%Y-%m-%d", time.gmtime()), "gateway": a.url, "tasks_planned": len(tasks), **summary(rows), "rows": rows}
    Path(a.out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
