"""How much work the gateway does for each request.

CPU time of the gateway process is counted, not the time on the clock, so other programs on the
machine do not change the result. The provider is a tiny server that answers at once.
Run: python bench/speed.py    (about 20 seconds, needs redis-server on the PATH)
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import aiohttp

ROOT = Path(__file__).parent.parent
REQUESTS, WARM_UP, AT_ONCE = 6000, 1000, 32
BODY = json.dumps({"choices": [{"message": {"role": "assistant", "content": "A rate limit protects a service. " * 8},
                                "finish_reason": "stop"}], "usage": {"prompt_tokens": 20, "completion_tokens": 60}}).encode()
REPLY = b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: %d\r\n\r\n" % len(BODY) + BODY


class Provider(asyncio.Protocol):
    def connection_made(self, transport):
        self.transport, self.data = transport, b""

    def data_received(self, data):
        self.data += data
        while (end := self.data.find(b"\r\n\r\n")) >= 0:
            head = self.data[:end].lower()
            size = int(head.split(b"content-length:")[1].split(b"\r\n")[0])
            if len(self.data) < end + 4 + size:
                return
            self.data = self.data[end + 4 + size:]
            self.transport.write(REPLY)


def cpu_seconds(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


async def main():
    sys.path.insert(0, str(ROOT / "bench"))
    from stack import port
    loop = asyncio.get_running_loop()
    server = await loop.create_server(Provider, "127.0.0.1", 0)
    provider = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    rp, gp = port(), port()
    env = {**os.environ, "GATEWAY_CONFIG": "bench/config.yaml", "REDIS_URL": f"redis://127.0.0.1:{rp}", "BENCH_KEY": "bench", "JOBS_KEY": "jobs",
           **{f"SIM_{n}_URL": provider for n in ("ALPHA", "BETA", "GAMMA")}, "LOG_LEVEL": "ERROR", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    redis = subprocess.Popen(["redis-server", "--port", str(rp), "--save", "", "--loglevel", "warning"], stdout=subprocess.DEVNULL)
    gateway = subprocess.Popen([sys.executable, "-m", "uvicorn", "--no-access-log", "--log-level", "error", "--timeout-keep-alive", "75", "--port", str(gp),
                                "--factory", "gateway.main:create_app"], cwd=ROOT, env=env)
    try:
        await asyncio.sleep(3)
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0)) as c:
            async def run(count):
                todo, times = iter(range(count)), []

                async def worker():
                    for i in todo:
                        t = time.perf_counter()
                        async with c.post(f"http://127.0.0.1:{gp}/v1/chat/completions", headers={"authorization": "Bearer bench"}, json={
                                "model": "failover", "max_tokens": 100, "messages": [{"role": "user", "content": f"Explain rate limiting in one line. {i}"}]}) as r:
                            assert r.status == 200, await r.text()
                            await r.read()
                        times.append((time.perf_counter() - t) * 1000)
                await asyncio.gather(*(worker() for _ in range(AT_ONCE)))
                return sorted(times)
            await run(WARM_UP)
            if os.getenv("PROFILE"):
                spy = subprocess.Popen(["py-spy", "record", "-d", "8", "-r", "400", "-f", "raw", "-o", os.environ["PROFILE"], "-p", str(gateway.pid)], stdout=subprocess.DEVNULL)
                await asyncio.sleep(.5)
            before = cpu_seconds(gateway.pid)
            await run(REQUESTS)
            ms = (cpu_seconds(gateway.pid) - before) * 1000 / REQUESTS
            if os.getenv("PROFILE"):
                spy.wait()
        return {"cpu_ms_per_request": round(ms, 2), "requests_per_second_per_core": round(1000 / ms)}
    finally:
        gateway.terminate()
        gateway.wait()
        redis.terminate()

if __name__ == "__main__":
    print(json.dumps(asyncio.run(main())))
