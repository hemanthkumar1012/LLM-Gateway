"""Own model servers: the vllm provider, its queue, and measurements that never hold text."""
import asyncio
import os
import re
import subprocess
import sys

import httpx
import pytest
import yaml

from conftest import ROOT, Api, free_port, wait
from gateway import local

REAL = '''# HELP vllm:num_requests_waiting Number of requests waiting to be processed.
# TYPE vllm:num_requests_waiting gauge
vllm:num_requests_waiting{engine="0",model_name="m"} 3.0
vllm:num_requests_waiting{engine="1",model_name="m"} 4.0
vllm:num_requests_waiting_by_reason{engine="0",model_name="m",reason="capacity"} 3.0
vllm:kv_cache_usage_perc{engine="0",model_name="m"} 0.25
vllm:prefix_cache_hits_total{engine="0",model_name="m"} 1.2e+03
vllm:request_queue_time_seconds_bucket{engine="0",le="0.3",model_name="m"} 9.0
vllm:request_queue_time_seconds_sum{engine="0",model_name="m"} 0.5
python_gc_objects_collected_total{generation="0"} 1.0
'''


def test_reading_the_metrics_page():
    got = local.read(REAL)
    assert got["vllm:num_requests_waiting"] == 7 and got["vllm:num_requests_waiting_by_reason"] == 3
    assert got["vllm:prefix_cache_hits"] == 1200 and got["vllm:request_queue_time_seconds_sum"] == .5
    assert not any("bucket" in k or "python" in k for k in got)


@pytest.fixture(scope="module")
def own(stack, tmp_path_factory):
    """A gateway with one server of its own (the stand-in) and a cloud provider behind it."""
    raw = yaml.safe_load(open(f"{ROOT}/tests/config.yaml"))
    raw["settings"].update(local_poll_s=.1, attempt_timeout_s=5, first_token_timeout_s=5)
    raw["providers"]["house"] = {"type": "vllm", "base_url_env": "HOUSE_URL", "max_waiting": 2}
    raw["routes"]["own"] = [{"provider": "house", "model": "stand-in", "input_per_m": 0, "output_per_m": 0}, raw["routes"]["demo"][2]]
    path = tmp_path_factory.mktemp("own") / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    vp, gp = free_port(), free_port()
    house = f"http://127.0.0.1:{vp}"
    env = {**os.environ, "GATEWAY_CONFIG": str(path), "REDIS_URL": stack["redis_url"], "ADMIN_KEY": "admin", "HOUSE_URL": house + "/v1",
           "SIM_ALPHA_URL": f"{stack['sim']}/alpha", "SIM_BETA_URL": f"{stack['sim']}/beta", "K_BIG": "big", "K_SMALL": "small", "K_SLOW": "slow",
           "K_MASK": "masked", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    uv = [sys.executable, "-m", "uvicorn", "--log-level", "warning", "--port"]
    procs = [subprocess.Popen([*uv, str(vp), "simulator.vllm:app"], cwd=ROOT, env=env),
             subprocess.Popen([*uv, str(gp), "--factory", "gateway.main:create_app"], cwd=ROOT, env=env)]
    try:
        wait(f"{house}/health")
        wait(f"http://127.0.0.1:{gp}/readyz")
        yield {**stack, "gw": [f"http://127.0.0.1:{gp}"], "house": house}
    finally:
        for p in procs:
            p.terminate()


@pytest.fixture
async def house(own):
    own["redis"].flushall()
    async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=100)) as c:
        a = Api(own, c)
        await a.sim("beta", mode="ok", latency_ms=2, calls=0)
        await c.post(own["house"] + "/control", json={"reset": True})
        await asyncio.sleep(.25)
        yield a


async def metric(a, name):
    text = (await a.c.get(a.stack["gw"][0] + "/metrics")).text
    return {labels: float(v) for labels, v in re.findall(rf"^{name}(\{{.*?\}}) (\S+)$", text, re.M)}


async def test_answers_whole_and_streamed(house):
    r = await house.ask(model="own", max_tokens=5)
    assert r.json()["model"] == "house/stand-in" and r.json()["usage"]["completion_tokens"] == 5
    s = await house.ask(model="own", max_tokens=5, stream=True)
    assert s.text.count('"content": "word "') == 5 and "[DONE]" in s.text


async def test_a_server_that_is_behind_is_asked_last(house):
    control = house.stack["house"] + "/control"
    await house.c.post(control, json={"pretend_waiting": 9})
    await asyncio.sleep(.3)
    r = await house.ask(model="own", max_tokens=5)
    assert [(a["target"], a["outcome"]) for a in r.json()["gateway"]["attempts"]] == [("house/stand-in", "busy"), ("beta/b", "ok")]
    await house.sim("beta", mode="error")  # nobody else is left, so waiting in the queue is better than an error
    assert (await house.ask(model="own", max_tokens=5)).json()["model"] == "house/stand-in"


async def test_without_metrics_the_server_is_simply_used(house):
    control = house.stack["house"] + "/control"
    await house.c.post(control, json={"pretend_waiting": 9})
    await asyncio.sleep(.3)
    await house.c.post(control, json={"metrics_down": True})
    await asyncio.sleep(.3)
    assert (await house.ask(model="own", max_tokens=5)).json()["model"] == "house/stand-in"


async def test_the_state_of_the_server_is_shown(house):
    begin = "The same long instruction for every request. " * 20
    for i in range(4):
        await house.ask(model="own", max_tokens=3, messages=[{"role": "user", "content": begin + str(i)}])
        await asyncio.sleep(.12)
    seen = await metric(house, "gateway_model_server")
    assert seen['{provider="house",what="prefix_hits"}'] > .8
    assert {'{provider="house",what="waiting"}', '{provider="house",what="kv_cache"}', '{provider="house",what="queue_s"}'} <= set(seen)


async def test_speed_first_token_and_overhead_are_kept_apart(house):
    before = await metric(house, "gateway_overhead_seconds_sum")
    await house.ask(model="own", max_tokens=30, stream=True)
    label = '{target="house/stand-in"}'
    assert (await metric(house, "gateway_provider_first_token_seconds_count"))[label] >= 1
    speed = (await metric(house, "gateway_provider_tokens_per_second_sum"))[label] / (await metric(house, "gateway_provider_tokens_per_second_count"))[label]
    assert 60 < speed < 130  # the stand-in needs a little over 8 ms for a token
    spent = (await metric(house, "gateway_overhead_seconds_sum"))['{route="own"}'] - before.get('{route="own"}', 0)
    assert 0 < spent < .1  # 30 tokens took over 240 ms, and none of that is the gateway's


async def test_names_that_users_choose_never_become_labels(house):
    before = len((await house.c.get(house.stack["gw"][0] + "/metrics")).text.splitlines())
    for i in range(15):
        await house.ask(model=f"made-up-{i}")
        await house.ask(model="own", max_tokens=2, user=f"user-{i}", headers={"idempotency-key": f"k{i}", "x-gateway-task": f"task-{i}"})
    text = (await house.c.get(house.stack["gw"][0] + "/metrics")).text
    assert "made-up" not in text and "user-1" not in text and "task-1" not in text
    assert len(text.splitlines()) - before < 60


async def test_spans_hold_numbers_and_no_text(monkeypatch):
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from gateway import providers, telemetry
    from gateway.config import Provider, Settings, Target
    from gateway.router import Router
    from test_reliability import NoStore
    kept = InMemorySpanExporter()
    tracing = TracerProvider()
    tracing.add_span_processor(SimpleSpanProcessor(kept))
    monkeypatch.setattr(telemetry, "tracer", tracing.get_tracer("t"))
    answers = iter([providers.ProviderError("http_500", "provider said: SECRET prompt"), providers.Chunk("SECRET answer", "stop", 7, 9)])

    async def complete(http, target, req):
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(providers, "complete", complete)
    line = [Target(Provider(n, "openai", "http://p"), "m", 1, 1) for n in ("one", "two")]
    await Router(None, NoStore(), Settings()).run(line, {"messages": [{"role": "user", "content": "SECRET"}], "max_tokens": 9}, "r", None, False)
    spans = kept.get_finished_spans()
    assert [s.attributes["gateway.outcome"] for s in spans] == ["http_500", "ok"]
    assert spans[1].attributes["gen_ai.usage.output_tokens"] == 9
    assert "SECRET" not in "".join(s.to_json() for s in spans)
