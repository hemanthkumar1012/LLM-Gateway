"""One provider that can work on 8 calls at once (100 a second) is asked for 150 a second:
50 from live users and 100 from background jobs.    python bench/overload.py
"""
import asyncio
import json
import time

import aiohttp

from stack import ROOT, stack

LIVE, JOBS, SECONDS = 50, 100, 30


async def case(name, **settings):
    # httpx is too slow as a load source here: it used a full core and its own delay looked like
    # the gateway's. aiohttp does not.
    async with stack(**settings) as (c, sim, gw), \
            aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0)) as load:
        await c.post(f"{sim}/alpha/control", json={"capacity": 8, "latency_ms": 80})
        cpu0 = time.process_time()
        results, rows, start = {}, [], time.perf_counter()

        async def one(kind, at):
            await asyncio.sleep(max(0, start + at - time.perf_counter()))
            t = time.perf_counter()
            try:
                async with load.post(gw + "/v1/chat/completions", headers={"authorization": f"Bearer {kind}"},
                                     json={"model": "single", "max_tokens": 50,
                                           "messages": [{"role": "user", "content": "hi"}]}) as r:
                    await r.read()
                    ok, why = r.status == 200, r.status
            except aiohttp.ClientError as e:
                ok, why = False, type(e).__name__
            results[why] = results.get(why, 0) + 1
            rows.append((kind, at, ok, (time.perf_counter() - t) * 1000))
        await asyncio.gather(*[one("bench", i / LIVE) for i in range(LIVE * SECONDS)],
                             *[one("jobs", i / JOBS) for i in range(JOBS * SECONDS)])
        out = {"case": name, "replies": {str(k): v for k, v in results.items()}}
        cpu = time.process_time() - cpu0
        out["load_script_cpu_pct"] = round(100 * cpu / SECONDS)
        for kind, label in (("bench", "live"), ("jobs", "batch")):
            part = [r for r in rows if r[0] == kind and r[1] >= 5]  # after a 5 s start
            ms = sorted(r[3] for r in part if r[2])
            out[label] = {"answered_pct": round(100 * sum(r[2] for r in part) / len(part), 1),
                          "p50_ms": round(ms[len(ms) // 2]) if ms else None,
                          "p99_ms": round(ms[int(len(ms) * .99)]) if ms else None}
        out["answers_per_s"] = round(sum(r[2] for r in rows if r[1] >= 5) / (SECONDS - 5), 1)
        print(json.dumps(out), flush=True)
        return out


async def main():
    res = [await case("nothing", adaptive_limits=False, breaker_enabled=False),
           await case("breaker only", adaptive_limits=False),
           await case("breaker + overload control")]
    with open(f"{ROOT}/bench/overload.json", "w") as f:
        json.dump({"live_per_s": LIVE, "batch_per_s": JOBS, "seconds": SECONDS, "results": res}, f, indent=2)

asyncio.run(main())
