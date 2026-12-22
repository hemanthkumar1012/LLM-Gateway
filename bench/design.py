"""Does the design studio predict the truth?

Three providers with long tails and random failures serve one route for a while. From that log alone
the planner predicts six other designs. Then every design is really run and measured.

    python bench/design.py         # about 5 minutes
"""
import asyncio
import json
import sys

from stack import ROOT, stack

sys.path.insert(0, ROOT)
from workspaces.planner import Line, Rules, plan  # noqa: E402

RATE, REQUESTS, WITHIN_MS = 100, 3000, 400
MSG = [{"role": "user", "content": "Explain rate limiting in one line."}]
LINES = {"sim-alpha/fast": (1.5, 7.5), "sim-beta/cheap": (0.3, 2.5), "sim-gamma/small": (0.1, 0.4)}
WORLD = {"alpha": {"latency_ms": 80, "spread": .6, "fail_share": .05}, "beta": {"latency_ms": 140, "spread": .4, "fail_share": .02},
         "gamma": {"latency_ms": 60, "spread": .9, "fail_share": .1}}
DESIGNS = [([0], False), ([1, 0], False), ([0, 1], True), ([2, 1], False), ([2, 0, 1], True), ([1, 2], True)]


def name(order, hedge):
    return "-".join("abc"[i] for i in order) + ("-hedged" if hedge else "")


async def run(c, url, route, count=REQUESTS):
    start, rows = asyncio.get_running_loop().time(), []

    async def one(n):
        await asyncio.sleep(max(0, start + n / RATE - asyncio.get_running_loop().time()))
        r = await c.post(f"{url}/v1/chat/completions", json={"model": route, "messages": MSG, "max_tokens": 100}, headers={"authorization": "Bearer bench"})
        body = r.json()
        attempts = body["gateway"]["attempts"] if r.status_code == 200 else body["error"]["attempts"]
        rows.append({"at_ms": n * 1000 // RATE, "main": True, "ok": r.status_code == 200, "usage": body.get("usage"),
                     "cost": body["gateway"]["cost_usd"] if r.status_code == 200 else 0, "ms": max(a["at"] + a["ms"] for a in attempts),
                     "attempts": [(a["target"], a["outcome"], a["ms"], a["at"]) for a in attempts]})
    await asyncio.gather(*(one(n) for n in range(count)))
    return rows


def measured(rows):
    times = sorted(r["ms"] for r in rows if r["ok"])
    return {"answered": len(times) / len(rows), "good": sum(t <= WITHIN_MS for t in times) / len(rows), "p50": times[len(times) // 2],
            "p95": times[int(len(times) * .95)], "p99": times[int(len(times) * .99)], "usd_per_1000": 1000 * sum(r["cost"] for r in rows) / len(rows)}


async def main():
    every = [*DESIGNS, ([0, 1, 2], False), *(([i], False) for i in (1, 2))]
    routes = {name(order, hedge): [dict(zip(("provider", "model", "input_per_m", "output_per_m"), (*key.split("/"), *price)))
                                   for key, price in (list(LINES.items())[i] for i in order)] for order, hedge in every}
    async with stack(routes, adaptive_limits=False, hedge_routes=[name(*d) for d in every if d[1]]) as (c, sim, url):
        for slot, state in WORLD.items():
            (await c.post(f"{sim}/{slot}/control", json=state)).raise_for_status()
        log = await run(c, url, name([0, 1, 2], False))
        for i in (1, 2):  # the backups are seldom asked, so the studio measures them with 300 small calls
            log += await run(c, url, name([i], False), 300)
        tokens = [r["usage"] for r in log if r["usage"]]
        tin, tout = (sum(u[k] for u in tokens) / len(tokens) for k in ("prompt_tokens", "completion_tokens"))
        lines = [Line(i, (tin * a + tout * b) / 1e6, tin * a / 1e6) for i, (a, b) in LINES.items()]
        # The settings of bench/config.yaml.
        predicted = plan(lines, log, ((0, 1, 2), False), Rules(2000, 10000, 100, .1), WITHIN_MS)["designs"]
        out = []
        for order, hedge in DESIGNS:
            guess = next(d for d in predicted if d["order"] == order and d["hedge"] == hedge)
            real = measured(await run(c, url, name(order, hedge)))
            out.append({"design": name(order, hedge), "order": order, "hedge": hedge, "real": real, "predicted": {k: guess[k] for k in real}})
            print(out[-1]["design"], {k: (round(out[-1]["predicted"][k], 4), round(real[k], 4)) for k in real}, flush=True)

    def off(key, relative=True):
        return max(abs(x["predicted"][key] - x["real"][key]) / (x["real"][key] if relative else 1) for x in out)
    summary = {"answered_points": round(100 * off("answered", False), 2), "good_points": round(100 * off("good", False), 2),
               "p50_pct": round(100 * off("p50"), 1), "p95_pct": round(100 * off("p95"), 1), "cost_pct": round(100 * off("usd_per_1000"), 1)}
    print("largest error:", summary)
    with open(f"{ROOT}/bench/design.json", "w") as f:
        json.dump({"requests": REQUESTS, "within_ms": WITHIN_MS, "largest_error": summary, "designs": out}, f, indent=1)

if __name__ == "__main__":
    asyncio.run(main())
