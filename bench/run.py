"""Load test with an outage in the middle.

Requests arrive at a fixed rate whether or not earlier ones have finished, so a slow gateway
cannot hide its delay. The main provider stops answering for 10 seconds of each run.

    python bench/run.py            # about 5 minutes, needs redis-server on the PATH
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import redis as redis_client
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RATE, SECONDS = 50, 33
DOWN, UP = 13.4, 23.4  # not a round number, so no internal timer lines up with it by luck
MSG = [{"role": "user", "content": "Explain rate limiting in one line."}]


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))] if xs else float("nan")


async def load(client, url, model, sim=None):
    rows, start = [], time.perf_counter()

    async def one(at):
        await asyncio.sleep(max(0, start + at - time.perf_counter()))
        t = time.perf_counter()
        try:
            r = await client.post(url, json={"model": model, "messages": MSG, "max_tokens": 100},
                                  headers={"authorization": "Bearer bench"})
            ok = r.status_code == 200
        except httpx.HTTPError:
            ok = False
        rows.append((at, ok, (time.perf_counter() - t) * 1000))

    async def outage():
        await asyncio.sleep(DOWN)
        await client.post(f"{sim}/alpha/control", json={"mode": "hang"})
        await asyncio.sleep(UP - DOWN)
        await client.post(f"{sim}/alpha/control", json={"mode": "ok"})

    jobs = [one(i / RATE) for i in range(RATE * SECONDS)]
    if sim:
        jobs.append(outage())
    await asyncio.gather(*jobs)
    return rows


def report(name, rows, outage=True):
    during = [r for r in rows if DOWN <= r[0] < UP]
    out = {"case": name, "requests": len(rows)}
    for label, part in ((("all", rows), ("outage", during)) if outage else (("all", rows),)):
        ms = [r[2] for r in part if r[1]]
        out[label] = {"success_pct": round(100 * sum(r[1] for r in part) / len(part), 2),
                      "slower_than_1s_pct": round(100 * sum(m > 1000 for m in ms) / max(1, len(ms)), 1),
                      "p50_ms": round(pct(ms, .5)), "p95_ms": round(pct(ms, .95)), "p99_ms": round(pct(ms, .99))}
    print(json.dumps(out))
    return out


async def main():
    rp, sp, g1, g2 = port(), port(), port(), port()
    sim = f"http://127.0.0.1:{sp}"
    raw = yaml.safe_load(open(f"{ROOT}/bench/config.yaml"))
    raw["settings"].update(breaker_enabled=False, adaptive_limits=False)
    off = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    yaml.safe_dump(raw, off)
    off.close()
    env = {**os.environ, "REDIS_URL": f"redis://127.0.0.1:{rp}", "SIM_ALPHA_URL": f"{sim}/alpha",
           "SIM_BETA_URL": f"{sim}/beta", "SIM_GAMMA_URL": f"{sim}/gamma",
           "BENCH_KEY": "bench", "JOBS_KEY": "jobs", "LOG_LEVEL": "ERROR",
           "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    uv = [sys.executable, "-m", "uvicorn", "--no-access-log", "--timeout-keep-alive", "75", "--log-level", "error", "--port"]
    gw = ["--factory", "gateway.main:create_app"]
    procs = [subprocess.Popen(["redis-server", "--port", str(rp), "--save", "", "--loglevel", "warning"],
                              stdout=subprocess.DEVNULL),
             subprocess.Popen(uv + [str(sp), "simulator.app:app"], cwd=ROOT, env=env),
             subprocess.Popen(uv + [str(g1), *gw], cwd=ROOT, env={**env, "GATEWAY_CONFIG": "bench/config.yaml"}),
             subprocess.Popen(uv + [str(g2), *gw], cwd=ROOT, env={**env, "GATEWAY_CONFIG": off.name})]
    results, redis = [], redis_client.Redis(port=rp)
    try:
        await asyncio.sleep(4)
        async with httpx.AsyncClient(timeout=30, trust_env=False,
                                     limits=httpx.Limits(max_connections=1000)) as c:
            path = "/v1/chat/completions"
            direct, through = [], []
            for i in range(600):  # alternate, one at a time, so both see the same machine
                for url, model, sink in ((f"{sim}/beta/chat/completions", "x", direct),
                                         (f"http://127.0.0.1:{g1}{path}", "failover", through)):
                    t = time.perf_counter()
                    r = await c.post(url, json={"model": model, "messages": MSG, "max_tokens": 100},
                                     headers={"authorization": "Bearer bench"})
                    r.raise_for_status()
                    if i >= 50:
                        sink.append((time.perf_counter() - t) * 1000)
            over = {"case": "overhead", "direct_p50_ms": round(pct(direct, .5), 1),
                    "gateway_p50_ms": round(pct(through, .5), 1),
                    "added_p50_ms": round(pct(through, .5) - pct(direct, .5), 1),
                    "added_p95_ms": round(pct(through, .95) - pct(direct, .95), 1)}
            print(json.dumps(over))
            results.append(over)
            async def calls():
                st = (await c.get(f"{sim}/control")).json()
                return sum(x["calls"] for x in st.values())

            def url(p):
                return f"http://127.0.0.1:{p}{path}"

            for name, p, model in (("one provider, no backup", g2, "single"),
                                   ("backup only", g2, "failover"),
                                   ("backup + breaker", g1, "failover"),
                                   ("backup + breaker + hedging", g1, "hedged")):
                redis.flushall()
                results.append(report("outage: " + name, await load(c, url(p), model, sim)))
                await asyncio.sleep(3)

            # A healthy provider with a slow tail: every 25th answer takes 1.5 s longer.
            await c.post(f"{sim}/alpha/control", json={"slow_every": 25})
            for name, model in (("no hedging", "failover"), ("hedging", "hedged")):
                redis.flushall()
                before = await calls()
                out = report("slow tail: " + name, await load(c, url(g1), model), outage=False)
                out["provider_calls_per_request"] = round((await calls() - before) / out["requests"], 3)
                print("  provider calls per request:", out["provider_calls_per_request"])
                results.append(out)

            for name, model in (("no cache", "failover"), ("cache", "cached")):
                await c.post(f"{sim}/alpha/control", json={"slow_every": 0})
                redis.flushall()
                before = await calls()
                rs = await asyncio.gather(*[c.post(url(g1), json={"model": model, "messages": MSG},
                                                   headers={"authorization": "Bearer bench"}) for _ in range(200)])
                out = {"case": f"200 identical at once: {name}", "ok": sum(r.status_code == 200 for r in rs),
                       "provider_calls": await calls() - before}
                print(json.dumps(out))
                results.append(out)
    finally:
        for p in reversed(procs):
            p.terminate()
        os.unlink(off.name)
    with open(f"{ROOT}/bench/results.json", "w") as f:
        json.dump({"rate_per_s": RATE, "seconds": SECONDS, "results": results}, f, indent=2)

asyncio.run(main())
