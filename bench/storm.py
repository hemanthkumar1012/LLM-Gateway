"""Do retries help in a short outage, and do they stay harmless in a long one?

One gateway, two simulated providers that fail at the same time. Every request is sent once by the
caller, so only the gateway's own retries count. Three settings meet the same traffic:
  off        every provider is asked once (the default)
  bounded    two more rounds, at most 1 retry per 10 requests plus a reserve of 100
  unbounded  the same rounds without that limit, to show what the limit is for
The last part sends each request twice, as a caller does after losing the connection.

    python bench/storm.py          # about 2 minutes, needs redis-server on the PATH
"""
import asyncio
import json
import time

from stack import ROOT, stack

RATE = 40
OUTAGES = {"short": (3, 0.6), "long": (3, 8)}  # starts after, lasts (seconds)
OPTIONS = {"off": {}, "bounded": dict(retry_rounds=2, retry_base_s=.5, retry_ratio=.1, retry_burst=100),
           "unbounded": dict(retry_rounds=2, retry_base_s=.5, retry_ratio=1000, retry_burst=100_000)}
MSG = [{"role": "user", "content": "Explain rate limiting in one line."}]


BASE = dict(breaker_enabled=False, limit_start=300)  # the breaker is tested in chaos.py; here only retries count


async def outage(name, options):
    after, lasts = OUTAGES[name]
    async with stack(**BASE, **options) as (c, sim, url):
        async def all_providers(mode):
            await asyncio.gather(*(c.post(f"{sim}/{n}/control", json={"mode": mode}) for n in ("alpha", "beta")))

        async def calls():
            state = (await c.get(f"{sim}/control")).json()
            return sum(p["calls"] for p in state.values())

        start, rows = time.perf_counter(), []

        async def one(n):
            await asyncio.sleep(max(0, start + n / RATE - time.perf_counter()))
            r = await c.post(f"{url}/v1/chat/completions", headers={"authorization": "Bearer bench"}, json={"model": "failover", "messages": MSG})
            rows.append((n / RATE, r.status_code))

        async def trouble():
            await asyncio.sleep(after)
            before = await calls()
            await all_providers("error")
            await asyncio.sleep(lasts)
            during = await calls() - before
            await all_providers("ok")
            return during
        total = round((after + lasts + 2) * RATE)
        during, *_ = await asyncio.gather(trouble(), *(one(n) for n in range(total)))
    hit = [status for at, status in rows if after <= at < after + lasts]
    return {"requests_in_outage": len(hit), "answered_pct": round(100 * hit.count(200) / len(hit), 1),
        "provider_calls_per_request": round(during / len(hit), 2)}


async def lost_connections(with_key, requests=100):
    async with stack(**BASE) as (c, sim, url):
        async def one(n):
            headers = {"authorization": "Bearer bench", **({"idempotency-key": f"request-{n}"} if with_key else {})}
            for _ in range(2):  # the first answer got lost on the way, so the caller asks again
                r = await c.post(f"{url}/v1/chat/completions", headers=headers, json={"model": "failover", "messages": MSG})
                assert r.status_code == 200, r.text
        await asyncio.gather(*(one(n) for n in range(requests)))
        state = (await c.get(f"{sim}/control")).json()
    return {"requests": requests, "sent": 2 * requests, "provider_calls": sum(p["calls"] for p in state.values())}


async def main():
    out = {"rate_per_s": RATE, "simulated": True,
           "outages": {o: {"seconds": OUTAGES[o][1], **{name: await outage(o, options) for name, options in OPTIONS.items()}} for o in OUTAGES},
           "lost_connections": {"without_key": await lost_connections(False), "with_key": await lost_connections(True)}}
    print(json.dumps(out, indent=1))
    with open(f"{ROOT}/bench/storm.json", "w") as f:
        json.dump(out, f, indent=1)

if __name__ == "__main__":
    asyncio.run(main())
