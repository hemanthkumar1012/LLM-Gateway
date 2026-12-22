"""Breaks one thing after another under load and checks what must never happen.

Three gateways share one Redis. Requests arrive at a fixed rate and behave like the OpenAI library:
a broken connection or a 5xx is tried again up to two times. The provider simulator keeps its own
books, so the money is checked against what was really billed, not against the gateway's own count.

    python bench/chaos.py          # about 2 minutes, needs redis-server on the PATH
"""
import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter

import httpx
import redis as redis_client
import yaml

from stack import ROOT, port


RATE, SECONDS = 60, 84
MSG = [{"role": "user", "content": "Explain rate limiting in one line."}]
PRICE = (3.0, 15.0)      # of the line that the small budget pays for
BUDGET_USD = 0.2         # is used up while Redis is being broken
HOLD_S = 14              # deadline + 10 x attempt timeout, see serve() in gateway/main.py

FAULTS = [(10, 16, "One gateway is killed"), (24, 34, "The main provider hangs"), (42, 44, "Redis freezes for 2 seconds"),
          (52, 53.5, "Redis is killed and restarted"), (62, 77, "Every gateway is replaced, one by one")]


def config():
    raw = yaml.safe_load(open(f"{ROOT}/bench/config.yaml"))
    raw["settings"].update(attempt_timeout_s=1, first_token_timeout_s=1, route_deadline_s=4)
    raw["routes"] = {"main": raw["routes"]["hedged"], "paid": [
        {"provider": "sim-gamma", "model": "dear", "input_per_m": PRICE[0], "output_per_m": PRICE[1]}]}
    raw["settings"].update(hedge_routes=["main"], cache_routes=[], learn_routes=[])
    raw["teams"][1].update(monthly_budget_usd=BUDGET_USD, priority="interactive")
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        yaml.safe_dump(raw, f)
    return f.name


class Stack:
    def __init__(self):
        self.rp, self.sp, self.ports = port(), port(), [port() for _ in range(3)]
        self.sim, self.dir = f"http://127.0.0.1:{self.sp}", tempfile.mkdtemp()
        self.env = {**os.environ, "REDIS_URL": f"redis://127.0.0.1:{self.rp}", "BENCH_KEY": "bench", "JOBS_KEY": "jobs", "LOG_LEVEL": "CRITICAL",
                    "GATEWAY_CONFIG": config(), "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
                    **{f"SIM_{n.upper()}_URL": f"{self.sim}/{n}" for n in ("alpha", "beta", "gamma")}}
        self.redis = self.start_redis()
        self.simulator = self.python(self.sp, "simulator.app:app")
        self.gateways = [self.start_gateway(i) for i in range(3)]

    def python(self, p, *app):
        return subprocess.Popen([sys.executable, "-m", "uvicorn", "--no-access-log", "--log-level", "critical", "--timeout-keep-alive", "75",
                                 "--port", str(p), *app], cwd=ROOT, env=self.env)

    def start_redis(self):
        return subprocess.Popen(["redis-server", "--port", str(self.rp), "--dir", self.dir, "--appendonly", "yes", "--save", "", "--loglevel", "warning"],
                                stdout=subprocess.DEVNULL)

    def start_gateway(self, i):
        return self.python(self.ports[i], "--factory", "gateway.main:create_app")

    def stop(self):
        for p in (*self.gateways, self.simulator, self.redis):
            p.kill()


def wait(url):
    for _ in range(300):
        try:
            if httpx.get(url, trust_env=False).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"{url} did not start")


async def main():
    s = Stack()
    in_service = {0, 1, 2}  # what a load balancer's health check would know
    rows = []
    try:
        for p in s.ports:
            wait(f"http://127.0.0.1:{p}/readyz")
        async with httpx.AsyncClient(timeout=15, trust_env=False, limits=httpx.Limits(max_connections=800, keepalive_expiry=4)) as c:
            start = time.perf_counter()

            async def at(t):
                await asyncio.sleep(max(0, start + t - time.perf_counter()))

            async def one(n):
                t0, team = n / RATE, ("bench", "main") if n % 4 else ("jobs", "paid")
                await at(t0)
                began, tries, status = time.perf_counter(), 0, 0
                for tries in range(3):
                    if tries:
                        await asyncio.sleep(.5 * tries)
                    choice = sorted(in_service)
                    p = s.ports[choice[(n + tries) % len(choice)]]
                    try:
                        r = await c.post(f"http://127.0.0.1:{p}/v1/chat/completions", headers={"authorization": f"Bearer {team[0]}"},
                                         json={"model": team[1], "messages": MSG, "max_tokens": 100})
                        status = r.status_code
                    except httpx.HTTPError:
                        status = 0
                    if status and status < 500:
                        break
                rows.append({"at": t0, "team": team[0], "status": status, "tries": tries + 1, "ms": round((time.perf_counter() - began) * 1000)})

            async def health(i, up):  # health checks need a moment to notice
                await asyncio.sleep(1)
                if up:
                    while True:
                        try:
                            if (await c.get(f"http://127.0.0.1:{s.ports[i]}/readyz")).status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(.2)
                    in_service.add(i)
                else:
                    in_service.discard(i)

            async def faults():
                await at(10)
                s.gateways[0].kill()
                await health(0, False)
                await at(14)
                s.gateways[0] = s.start_gateway(0)
                await health(0, True)
                await at(24)
                await c.post(f"{s.sim}/alpha/control", json={"mode": "hang"})
                await at(34)
                await c.post(f"{s.sim}/alpha/control", json={"mode": "ok"})
                await at(42)
                s.redis.send_signal(signal.SIGSTOP)
                await at(44)
                s.redis.send_signal(signal.SIGCONT)
                await at(52)
                s.redis.kill()
                s.redis.wait()
                await at(53)
                s.redis = s.start_redis()
                for i in range(3):  # a rolling update: out of service first, then a polite stop
                    await at(62 + 5 * i)
                    in_service.discard(i)
                    await asyncio.sleep(.5)
                    s.gateways[i].terminate()
                    await asyncio.to_thread(s.gateways[i].wait)
                    s.gateways[i] = s.start_gateway(i)
                    await health(i, True)

            await asyncio.gather(faults(), *(one(n) for n in range(RATE * SECONDS)))
            await asyncio.sleep(HOLD_S + 1)  # all holds of dead gateways have expired
            # The next request clears expired holds away. It asks for more than is left, so it is refused.
            last = await c.post(f"http://127.0.0.1:{s.ports[0]}/v1/chat/completions", headers={"authorization": "Bearer jobs"},
                                json={"model": "paid", "messages": MSG, "max_tokens": 5000})
            billed = (await c.get(f"{s.sim}/control")).json()["gamma"]["billed"]
        r = redis_client.Redis(port=s.rp, decode_responses=True)
        month = time.strftime("%Y-%m", time.gmtime())
        counted = int(r.get(f"budget:{{jobs}}:{month}:spent")) / 1e6
        held = int(r.hget(f"budget:{{jobs}}:{month}:holds", "_total") or 0) / 1e6
    finally:
        s.stop()

    main_rows = [x for x in rows if x["team"] == "bench"]
    seconds = [{"at": t, "good": 0, "slow": 0, "retried": 0, "failed": 0} for t in range(SECONDS)]
    for x in main_rows:
        kind = "failed" if x["status"] != 200 else "retried" if x["tries"] > 1 else "slow" if x["ms"] > 1000 else "good"
        seconds[int(x["at"])][kind] += 1
    really = (billed[0] * PRICE[0] + billed[1] * PRICE[1]) / 1e6
    paid = Counter(x["status"] for x in rows if x["team"] == "jobs")

    def share(rows):
        return {"requests": len(rows), "answered_pct": round(100 * sum(x["status"] == 200 for x in rows) / len(rows), 2),
                "first_try_pct": round(100 * sum(x["status"] == 200 and x["tries"] == 1 for x in rows) / len(rows), 2)}
    out = {"rate_per_s": RATE, "seconds": SECONDS, "timeline": seconds, "all": share(main_rows),
           "faults": [{"from": a, "to": b, "what": what, **share([x for x in main_rows if a <= x["at"] < b])} for a, b, what in FAULTS],
           "money": {"budget_usd": BUDGET_USD, "billed_usd": round(really, 6), "counted_usd": round(counted, 6), "still_held_usd": held,
                     "answered": paid[200], "refused": paid[402], "last_status": last.status_code},
           "promises": {"billed never above the budget": really <= BUDGET_USD, "counted never below what was billed": counted >= really - 1e-9,
                        "nothing stays on hold": held == 0}}
    print(json.dumps({k: v for k, v in out.items() if k != "timeline"}, indent=1))
    with open(f"{ROOT}/bench/chaos.json", "w") as f:
        json.dump(out, f, indent=1)
    if not all(out["promises"].values()):
        sys.exit("a promise was broken")

if __name__ == "__main__":
    asyncio.run(main())
