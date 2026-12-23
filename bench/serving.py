"""Measures a model server of your own, alone and behind the gateway, with the same requests.

    python bench/serving.py                                   # the stand-in: tests the method, no GPU
    python bench/serving.py --url http://localhost:8001/v1 --model my-model     # a real vLLM server

Kept apart: time to first token, tokens per second, waiting in the server's queue, and the time that
the gateway itself adds. GPU memory is read from nvidia-smi if there is one, and is otherwise null.
To compare batching, prefix caching or quantization on a GPU, start vLLM with each setting, run this
once for each with --name, and compare the files.
"""
import argparse
import asyncio
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

import httpx
import yaml

from stack import ROOT, port

sys.path.insert(0, ROOT)
from gateway.local import _rate, read  # noqa: E402

LONG = "You are a careful assistant of a railway company. Follow the rules below in every answer. " * 12


def percentile(values, p):
    return round(sorted(values)[min(len(values) - 1, int(len(values) * p))], 1) if values else None


async def one(c, url, model, prompt, tokens, key=None):
    began, first, last, made = time.perf_counter(), None, None, 0
    async with c.stream("POST", url + "/chat/completions", headers={"authorization": f"Bearer {key}"} if key else {}, json={
            "model": model, "stream": True, "max_tokens": tokens, "temperature": 0, **({} if key else {"stream_options": {"include_usage": True}}),
            "messages": [{"role": "user", "content": prompt}]}) as r:
        if r.status_code != 200:
            raise RuntimeError(f"{r.status_code}: {(await r.aread())[:200]}")
        async for line in r.aiter_lines():
            if not line.startswith("data: {"):
                continue
            d = json.loads(line[6:])
            if any(x["delta"].get("content") for x in d["choices"]):
                last = time.perf_counter()
                first = first or last
            made = (d.get("usage") or {}).get("completion_tokens") or made
    return {"ttft_ms": (first - began) * 1000, "per_s": (made - 1) / (last - first) if made > 1 and last > first else None, "tokens": made}


async def load(c, url, model, metrics, *, requests, at_once, tokens, shared, key=None):
    """`shared` = every prompt begins with the same long instruction."""
    before = read((await c.get(metrics)).text)
    places, began, tag = asyncio.Semaphore(at_once), time.perf_counter(), os.urandom(4).hex()

    async def turn(i):
        async with places:
            words = LONG if shared else " ".join(f"{tag}{i}x{n}" for n in range(len(LONG.split())))
            return await one(c, url, model, f"{words} Question {tag} {i}: when does the next train leave?", tokens, key)
    rows = await asyncio.gather(*(turn(i) for i in range(requests)))
    took, now = time.perf_counter() - began, read((await c.get(metrics)).text)
    queue = _rate(now, before, "vllm:request_queue_time_seconds_sum", "vllm:request_queue_time_seconds_count")
    hits = _rate(now, before, "vllm:prefix_cache_hits", "vllm:prefix_cache_queries")
    return {"ttft_p50_ms": percentile([r["ttft_ms"] for r in rows], .5), "ttft_p95_ms": percentile([r["ttft_ms"] for r in rows], .95),
            "tokens_per_s_each": round(statistics.median([r["per_s"] for r in rows if r["per_s"]]), 1),
            "tokens_per_s_all": round(sum(r["tokens"] for r in rows) / took, 1),
            "server_queue_ms": None if queue is None else round(queue * 1000, 1), "prefix_hits": None if hits is None else round(hits, 3)}


def gpu_memory():
    if not shutil.which("nvidia-smi"):
        return None
    out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader"], capture_output=True, text=True)
    return out.stdout.strip().splitlines() or None


async def main(a):
    procs, stand_in = [], not a.url
    rp, gp = port(), port()
    env = {**os.environ, "REDIS_URL": f"redis://127.0.0.1:{rp}", "BENCH_KEY": "bench", "LOG_LEVEL": "ERROR", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    uv = [sys.executable, "-m", "uvicorn", "--no-access-log", "--log-level", "error", "--port"]
    if stand_in:
        vp = port()
        a.url, a.model = f"http://127.0.0.1:{vp}/v1", "stand-in"
        procs.append(subprocess.Popen([*uv, str(vp), "simulator.vllm:app"], cwd=ROOT, env=env))
    root = a.url.removesuffix("/v1")
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        yaml.safe_dump({"settings": {"attempt_timeout_s": 120, "first_token_timeout_s": 120, "route_deadline_s": 240, "limit_start": 200, "cache_routes": []},
                        "providers": {"house": {"type": "vllm", "base_url": a.url}}, "routes": {"own": [{"provider": "house", "model": a.model, "input_per_m": 0, "output_per_m": 0}]},
                        "teams": [{"name": "bench", "key_env": "BENCH_KEY", "rpm": 10**6, "tpm": 10**9, "monthly_budget_usd": 1}]}, f)
    procs += [subprocess.Popen(["redis-server", "--port", str(rp), "--save", ""], stdout=subprocess.DEVNULL),
              subprocess.Popen([*uv, str(gp), "--factory", "gateway.main:create_app"], cwd=ROOT, env={**env, "GATEWAY_CONFIG": f.name})]
    gateway, metrics, same = f"http://127.0.0.1:{gp}", root + "/metrics", dict(requests=a.requests, tokens=a.tokens)
    out = {"simulated": stand_in, "server": "simulator/vllm.py, invented speeds" if stand_in else a.model, "name": None if stand_in else a.name, "requests": a.requests,
           "tokens": a.tokens, "gpu": gpu_memory()}
    try:
        async with httpx.AsyncClient(timeout=300, trust_env=False, limits=httpx.Limits(max_connections=200)) as c:
            for url in (root + "/health", gateway + "/readyz"):
                for _ in range(100):
                    try:
                        if (await c.get(url)).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(.1)

            async def setting(**control):
                if stand_in:
                    await c.post(root + "/control", json={"reset": True, **control})
            await load(c, a.url, a.model, metrics, requests=8, at_once=4, tokens=8, shared=False)  # warm up
            # one after another, so that nothing waits and only the gateway makes the difference
            await setting()
            pairs = {"direct": [], "gateway": []}
            for i in range(a.requests):
                for name in (("direct", "gateway"), ("gateway", "direct"))[i % 2]:
                    where = (a.url, a.model, None) if name == "direct" else (gateway + "/v1", "own", "bench")
                    pairs[name].append((await one(c, *where[:2], f"{name} {i} {os.urandom(3).hex()} short question", 2, where[2]))["ttft_ms"])
            page = (await c.get(gateway + "/metrics")).text
            inside = {k: float(page.split(f'gateway_overhead_seconds_{k}{{route="own"}} ')[1].split("\n")[0]) for k in ("sum", "count")}
            out["gateway_adds"] = {"ttft_direct_p50_ms": percentile(pairs["direct"], .5), "ttft_through_gateway_p50_ms": percentile(pairs["gateway"], .5),
                                   "own_metric_mean_ms": round(1000 * inside["sum"] / inside["count"], 2)}
            await setting()
            out["one_at_a_time"] = await load(c, gateway + "/v1", "own", metrics, at_once=1, shared=False, key="bench", **{**same, "requests": min(12, a.requests)})
            await setting()
            out["many_at_once"] = await load(c, gateway + "/v1", "own", metrics, at_once=a.at_once, shared=False, key="bench", **same)
            await setting()
            out["many_with_the_same_beginning"] = await load(c, gateway + "/v1", "own", metrics, at_once=a.at_once, shared=True, key="bench", **same)
            if stand_in:
                await setting(prefix_cache=False)
                out["the_same_without_prefix_cache"] = await load(c, gateway + "/v1", "own", metrics, at_once=a.at_once, shared=True, key="bench", **same)
    finally:
        for p in reversed(procs):
            p.terminate()
            p.wait()
        os.unlink(f.name)
    print(json.dumps(out, indent=1))
    target = f"{ROOT}/bench/serving{'' if stand_in else '-' + a.name}.json"
    with open(target, "w") as f:
        json.dump(out, f, indent=1)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url")
    p.add_argument("--model", default="stand-in")
    p.add_argument("--name", default="real")
    p.add_argument("--requests", type=int, default=60)
    p.add_argument("--at-once", type=int, default=16)
    p.add_argument("--tokens", type=int, default=40)
    asyncio.run(main(p.parse_args()))
