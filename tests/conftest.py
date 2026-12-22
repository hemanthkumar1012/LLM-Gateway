"""Starts a real Redis, a real provider simulator and TWO real gateways that share the Redis."""
import os
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import pytest
import redis as sync_redis

ROOT = os.path.dirname(os.path.dirname(__file__))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(url):
    for _ in range(400):
        try:
            if httpx.get(url).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"{url} did not start")


@pytest.fixture(scope="session")
def stack():
    rp, sp, g1, g2 = (free_port() for _ in range(4))
    sim = f"http://127.0.0.1:{sp}"
    env = {**os.environ, "GATEWAY_CONFIG": f"{ROOT}/tests/config.yaml", "REDIS_URL": f"redis://127.0.0.1:{rp}",
           "SIM_ALPHA_URL": f"{sim}/alpha", "SIM_BETA_URL": f"{sim}/beta", "K_BIG": "big", "K_SLOW": "slow",
           "K_SMALL": "small", "K_MASK": "masked", "ADMIN_KEY": "admin", "AGENT_DEMO": "true", "WORKSPACES": "true", "MASTER_KEY": "test",
           "DATABASE_URL": os.getenv("TEST_DATABASE_URL", ""), "SQLITE_PATH": os.path.join(tempfile.mkdtemp(), "test.db"), "SIMULATOR_URL": sim, "ALERT_TEST_URL": f"{sim}/hooks/", "ALERT_EVERY_S": "0.5", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    uv = [sys.executable, "-m", "uvicorn", "--log-level", "warning", "--port"]
    procs = [subprocess.Popen(["redis-server", "--port", str(rp), "--save", "", "--loglevel", "warning"]),
             subprocess.Popen(uv + [str(sp), "simulator.app:app"], cwd=ROOT, env=env)]
    procs += [subprocess.Popen(uv + [str(p), "--factory", "gateway.main:create_app"], cwd=ROOT, env=env)
              for p in (g1, g2)]
    try:
        wait(f"{sim}/control")
        for p in (g1, g2):
            wait(f"http://127.0.0.1:{p}/readyz")
        yield {"redis_url": env["REDIS_URL"], "redis": sync_redis.Redis(port=rp, decode_responses=True), "sim": sim,
               "gw": [f"http://127.0.0.1:{g1}", f"http://127.0.0.1:{g2}"], "redis_proc": procs[0]}
    finally:
        for p in reversed(procs):
            p.terminate()


class Api:
    def __init__(self, stack, client):
        self.stack, self.c = stack, client

    async def ask(self, key="big", gw=0, **body):
        body = {"model": "demo", "messages": [{"role": "user", "content": "hello"}], **body}
        extra = body.pop("headers", {})
        return await self.c.post(self.stack["gw"][gw] + "/v1/chat/completions", json=body,
                                 headers={"authorization": f"Bearer {key}", **extra})

    async def sim(self, name, **kw):
        return (await self.c.post(f"{self.stack['sim']}/{name}/control", json=kw)).json()

    async def status(self):
        r = await self.c.get(self.stack["gw"][0] + "/admin/status", headers={"authorization": "Bearer admin"})
        d = r.json()
        return ({t["id"]: t["breaker"] for t in d["targets"]}, {t["name"]: t for t in d["teams"]})


@pytest.fixture
async def api(stack):
    stack["redis"].flushall()
    async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=300)) as c:
        a = Api(stack, c)
        for n in ("alpha", "beta"):
            await a.sim(n, mode="ok", latency_ms=5, calls=0, slow_every=0, capacity=0)
        yield a
