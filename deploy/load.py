"""Runs inside the cluster while the gateways are replaced. Any failed request fails the check. No retries."""
import asyncio
import sys

import httpx

RATE, SECONDS = 30, 75


async def main():
    failed = []
    # A new connection for each request, so that every pod gets its share.
    async with httpx.AsyncClient(timeout=20, limits=httpx.Limits(max_keepalive_connections=0)) as c:
        async def one(n):
            await asyncio.sleep(n / RATE)
            try:
                r = await c.post("http://gateway/v1/chat/completions", headers={"authorization": "Bearer demo-search"},
                                 json={"model": "demo", "messages": [{"role": "user", "content": f"hello {n}"}]})
                if r.status_code != 200:
                    failed.append(f"{r.status_code} {r.text[:100]}")
            except httpx.HTTPError as e:
                failed.append(repr(e))
        await asyncio.gather(*(one(n) for n in range(RATE * SECONDS)))
    print(f"{RATE * SECONDS} requests, {len(failed)} failed", *failed[:5], sep="\n")
    sys.exit(bool(failed))

asyncio.run(main())
