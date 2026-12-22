"""Starts Redis, the simulator and one gateway for a benchmark."""
import asyncio
import contextlib
import os
import socket
import subprocess
import sys
import tempfile

import httpx
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.asynccontextmanager
async def stack(routes=None, **settings):
    rp, sp, gp = port(), port(), port()
    sim = f"http://127.0.0.1:{sp}"
    raw = yaml.safe_load(open(f"{ROOT}/bench/config.yaml"))
    raw["settings"].update(settings)
    raw["routes"].update(routes or {})
    with tempfile.TemporaryDirectory() as d:
        with open(f"{d}/c.yaml", "w") as f:
            yaml.safe_dump(raw, f)
        env = {**os.environ, "GATEWAY_CONFIG": f"{d}/c.yaml", "REDIS_URL": f"redis://127.0.0.1:{rp}",
               "SIM_ALPHA_URL": f"{sim}/alpha", "SIM_BETA_URL": f"{sim}/beta", "SIM_GAMMA_URL": f"{sim}/gamma",
               "BENCH_KEY": "bench", "JOBS_KEY": "jobs", "ADMIN_KEY": "admin", "LOG_LEVEL": "ERROR",
               "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
        uv = [sys.executable, "-m", "uvicorn", "--no-access-log", "--timeout-keep-alive", "75", "--log-level", "error", "--port"]
        procs = [subprocess.Popen(["redis-server", "--port", str(rp), "--save", ""], stdout=subprocess.DEVNULL),
                 subprocess.Popen(uv + [str(sp), "simulator.app:app"], cwd=ROOT, env=env),
                 subprocess.Popen(uv + [str(gp), "--factory", "gateway.main:create_app"], cwd=ROOT, env=env)]
        try:
            await asyncio.sleep(3)
            async with httpx.AsyncClient(timeout=30, trust_env=False,
                                         limits=httpx.Limits(max_connections=2000)) as c:
                yield c, sim, f"http://127.0.0.1:{gp}"
        finally:
            for p in reversed(procs):  # the gateway first, so it can still settle in Redis
                p.terminate()
                p.wait()
