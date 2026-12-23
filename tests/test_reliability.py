"""Retries, client disconnects and idempotency keys. Two gateways, one Redis, all options switched on.
The last tests run the router alone, with a clock-free pretend provider, to count every call."""
import asyncio
import json
import os
import random
import subprocess
import sys

import httpx
import pytest
import yaml

from gateway import providers
from gateway.config import Provider, Settings, Target
from gateway.providers import Chunk, ProviderError
from gateway.router import AllFailed, Router

from conftest import ROOT, Api, free_port, wait


@pytest.fixture(scope="module")
def careful(stack, tmp_path_factory):
    """Two more gateways on the same Redis and simulator, with the new options on."""
    raw = yaml.safe_load(open(f"{ROOT}/tests/config.yaml"))
    raw["settings"].update(retry_rounds=2, max_attempts=4, retry_base_s=0.1, retry_burst=1000, cancel_on_disconnect=True,
                           breaker_min_failures=50, breaker_window_calls=60)
    path = tmp_path_factory.mktemp("careful") / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    env = {**os.environ, "GATEWAY_CONFIG": str(path), "REDIS_URL": stack["redis_url"], "ADMIN_KEY": "admin",
           "SIM_ALPHA_URL": f"{stack['sim']}/alpha", "SIM_BETA_URL": f"{stack['sim']}/beta",
           "K_BIG": "big", "K_SLOW": "slow", "K_SMALL": "small", "K_MASK": "masked", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    ports = [free_port(), free_port()]
    procs = [subprocess.Popen([sys.executable, "-m", "uvicorn", "--log-level", "warning", "--port", str(p), "--factory",
                               "gateway.main:create_app"], cwd=ROOT, env=env) for p in ports]
    try:
        for p in ports:
            wait(f"http://127.0.0.1:{p}/readyz")
        yield {**stack, "gw": [f"http://127.0.0.1:{p}" for p in ports]}
    finally:
        for p in procs:
            p.terminate()


@pytest.fixture
async def safe(careful):
    careful["redis"].flushall()
    async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=300)) as c:
        a = Api(careful, c)
        for n in ("alpha", "beta"):
            await a.sim(n, mode="ok", latency_ms=5, calls=0, slow_every=0, capacity=0)
        yield a


def once(key, **extra):
    return {"idempotency-key": key, **extra}


def outcomes(r):
    d = r.json()
    return [(a["target"], a["outcome"]) for a in (d.get("gateway") or d["error"])["attempts"]]


# ---- retries
async def test_without_the_options_every_provider_is_asked_once(api):
    for n in ("alpha", "beta"):
        await api.sim(n, mode="error")
    assert outcomes(await api.ask()) == [("alpha/a", "http_503"), ("beta/b", "http_503")]


async def test_a_short_outage_of_everything_is_survived(safe):
    for n in ("alpha", "beta"):
        await safe.sim(n, mode="error")
    asking = asyncio.create_task(safe.ask())
    await asyncio.sleep(0.03)
    for n in ("alpha", "beta"):
        await safe.sim(n, mode="ok")
    r = await asking
    assert r.status_code == 200
    assert outcomes(r)[-1][1] == "ok"


async def test_the_attempt_budget_counts_all_providers_together(safe):
    for n in ("alpha", "beta"):
        await safe.sim(n, mode="error")
    r = await safe.ask()
    assert r.status_code == 503 and len(outcomes(r)) == 4
    assert (await safe.sim("alpha"))["calls"] + (await safe.sim("beta"))["calls"] == 4


async def test_a_timeout_is_not_asked_again(safe):
    """The provider may still be writing, and may charge for it."""
    await safe.sim("beta", mode="hang")
    r = await safe.ask(model="private")
    assert outcomes(r) == [("beta/b", "timeout")]
    d = r.json()["error"]
    assert d["attempts"][0]["billing"] == "possible" and d["unconfirmed_usd"] > 0
    team = (await safe.status())[1]["big"]
    assert team["spent_usd"] == team["held_usd"] == 0  # known, but not charged to the caller


async def test_a_hint_longer_than_the_time_left_is_not_waited_for(safe):
    await safe.sim("beta", mode="ratelimit")  # asks for 2 seconds
    r = await safe.ask(model="private", headers={"x-gateway-timeout-ms": "800"})
    assert r.status_code == 503 and outcomes(r) == [("beta/b", "rate_limited")]
    assert r.json()["error"]["attempts"][0]["billing"] == "none"
    assert int(r.headers["retry-after"]) >= 2


async def test_a_hint_that_fits_is_respected(safe):
    await safe.sim("beta", mode="ratelimit")
    asking = asyncio.create_task(safe.ask(model="private"))
    await asyncio.sleep(0.5)
    await safe.sim("beta", mode="ok")
    r = await asking
    assert r.status_code == 200
    first, second = r.json()["gateway"]["attempts"]
    assert second["at"] - first["at"] >= 2000


async def test_a_caller_may_shorten_the_deadline_but_not_extend_it(safe):
    await safe.sim("beta", mode="hang")
    r = await safe.ask(model="private", headers={"x-gateway-timeout-ms": "300"})
    assert r.json()["error"]["attempts"][0]["ms"] < 600
    assert (await safe.ask(headers={"x-gateway-timeout-ms": "soon"})).status_code == 400


async def test_a_broken_stream_never_continues_with_another_answer(safe):
    await safe.sim("alpha", mode="cut")
    r = await safe.ask(stream=True)
    assert "stream_interrupted" in r.text and "answer from beta" not in r.text
    assert (await safe.sim("beta"))["calls"] == 0


# ---- the caller leaves
async def test_leaving_stops_the_call_and_charges_the_prompt(safe):
    await safe.sim("beta", mode="hang")
    with pytest.raises(httpx.ReadTimeout):
        await safe.c.post(safe.stack["gw"][0] + "/v1/chat/completions", timeout=0.3, headers={"authorization": "Bearer big"},
                          json={"model": "private", "messages": [{"role": "user", "content": "x" * 3000}]})
    for _ in range(20):
        await asyncio.sleep(0.03)
        team = (await safe.status())[1]["big"]
        if team["spent_usd"]:
            break
    assert team["held_usd"] == 0 and team["spent_usd"] == pytest.approx(0.010, rel=.05)  # about 1,000 tokens at $10 per million


# ---- idempotency keys
async def test_the_same_key_gives_the_same_answer_and_one_bill(safe):
    first = await safe.ask(headers=once("order-1"))
    spent = (await safe.status())[1]["big"]["spent_usd"]
    again = await safe.ask(gw=1, headers=once("order-1"))
    assert again.status_code == 200 and again.headers["idempotent-replayed"] == "true"
    assert again.json()["choices"] == first.json()["choices"] and again.json()["usage"] == first.json()["usage"]
    assert again.json()["id"] == first.json()["id"] and again.json()["gateway"]["cost_usd"] == 0
    assert (await safe.sim("alpha"))["calls"] == 1
    assert (await safe.status())[1]["big"]["spent_usd"] == spent


async def test_many_copies_at_once_share_one_call_across_gateways(safe):
    await safe.sim("alpha", latency_ms=200)
    rs = await asyncio.gather(*(safe.ask(gw=i % 2, headers=once("burst")) for i in range(20)))
    assert {r.status_code for r in rs} == {200} and len({r.json()["id"] for r in rs}) == 1
    assert (await safe.sim("alpha"))["calls"] == 1


async def test_another_payload_under_the_same_key_is_refused(safe):
    await safe.ask(headers=once("order-2"))
    r = await safe.ask(headers=once("order-2"), messages=[{"role": "user", "content": "something else"}])
    assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_key_reused"
    assert (await safe.sim("alpha"))["calls"] == 1


async def test_a_key_belongs_to_one_team(safe):
    await safe.ask(headers=once("shared"))
    r = await safe.ask(key="small", headers=once("shared"), messages=[{"role": "user", "content": "other team"}])
    assert r.status_code == 200 and "idempotent-replayed" not in r.headers


async def test_two_payloads_that_look_the_same_when_masked_are_still_different(safe):
    ask = lambda mail: safe.ask(key="masked", headers=once("mail"), messages=[{"role": "user", "content": f"Write to {mail}"}])
    assert (await ask("a@example.com")).status_code == 200
    assert (await ask("b@example.com")).status_code == 422
    stored = "".join(str(safe.stack["redis"].hgetall(k)) for k in safe.stack["redis"].scan_iter("idem:*"))
    assert stored and "example.com" not in stored and "mail'" not in stored


async def test_a_clear_failure_frees_the_key(safe):
    for n in ("alpha", "beta"):
        await safe.sim(n, mode="error")
    assert (await safe.ask(headers=once("retry-me"))).status_code == 503
    for n in ("alpha", "beta"):
        await safe.sim(n, mode="ok")
    assert (await safe.ask(headers=once("retry-me"))).status_code == 200


async def test_an_unclear_end_is_reported_and_not_repeated(safe):
    await safe.sim("alpha", mode="cut")
    assert "stream_interrupted" in (await safe.ask(stream=True, headers=once("cut"))).text
    r = await safe.ask(stream=True, headers=once("cut"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "idempotency_outcome_unknown"
    assert (await safe.sim("alpha"))["calls"] == 1


async def test_a_gateway_that_died_leaves_an_unknown_outcome(safe):
    await safe.sim("alpha", latency_ms=100)
    first = asyncio.create_task(safe.ask(headers=once("crash")))
    await asyncio.sleep(0.05)
    redis = safe.stack["redis"]
    key = next(redis.scan_iter("idem:*"))
    redis.hset(key, "lease", 1)  # as if its time had run out long ago
    r = await safe.ask(gw=1, headers=once("crash"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "idempotency_outcome_unknown"
    assert (await first).status_code == 200  # it was only slow: the answer is kept after all
    assert (await safe.ask(headers=once("crash"))).headers["idempotent-replayed"] == "true"


async def test_a_finished_key_expires(safe):
    await safe.ask(headers=once("old"))
    redis = safe.stack["redis"]
    key = next(redis.scan_iter("idem:*"))
    assert 86000 < redis.ttl(key) <= 86400
    redis.delete(key)
    assert "idempotent-replayed" not in (await safe.ask(headers=once("old"))).headers


async def test_a_replayed_stream_is_a_stream(safe):
    first = (await safe.ask(stream=True, headers=once("s"))).text
    r = await safe.ask(stream=True, headers=once("s"))
    text = lambda t: "".join(c["delta"].get("content", "") for line in t.splitlines() if line.startswith("data: {")
                             for c in json.loads(line[6:])["choices"])
    assert r.headers["idempotent-replayed"] == "true" and text(r.text) == text(first) != ""
    assert (await safe.sim("alpha"))["calls"] == 1


async def test_tool_calls_are_replayed_too(safe):
    tool = {"type": "function", "function": {"name": "find_order", "parameters": {
        "type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}}
    body = dict(tools=[tool], tool_choice="required", headers=once("tool"))
    first, second = await safe.ask(**body), await safe.ask(**body)
    assert first.json()["choices"][0]["message"]["tool_calls"]
    assert second.json()["choices"] == first.json()["choices"]


async def test_a_retry_after_leaving_gets_the_finished_answer(safe):
    """With a key, the call goes on when the caller leaves, because the answer is wanted later."""
    await safe.sim("alpha", latency_ms=400)
    with pytest.raises(httpx.ReadTimeout):
        await safe.c.post(safe.stack["gw"][0] + "/v1/chat/completions", timeout=0.15, headers={"authorization": "Bearer big", **once("gone")},
                          json={"model": "demo", "messages": [{"role": "user", "content": "hello"}]})
    r = await safe.ask(headers=once("gone"))
    assert r.status_code == 200 and r.headers["idempotent-replayed"] == "true"
    assert (await safe.sim("alpha"))["calls"] == 1


@pytest.mark.parametrize("key", ["", "x" * 256, "two\twords"])
async def test_strange_keys_are_refused(safe, key):
    assert (await safe.ask(headers=once(key))).status_code == 400


# ---- the router alone
class Pretend:
    """Counts calls and starts nothing on the network."""

    def __init__(self, fails, ms=0):
        self.calls, self.running, self.most, self.fails, self.ms = 0, 0, 0, fails, ms

    async def complete(self, http, target, req):
        self.calls += 1
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            await asyncio.sleep(self.ms / 1000)
            if error := self.fails(self.calls):
                raise error
            return Chunk("ok", "stop", 5, 5)
        finally:
            self.running -= 1


class NoStore:
    async def breaker_acquire(self, _):
        return 1

    async def breaker_report(self, *_):
        return False


def down(_):
    return ProviderError("http_503", "down")


async def storm(monkeypatch, provider, requests=200, **settings):
    monkeypatch.setattr(providers, "complete", provider.complete)
    router = Router(None, NoStore(), Settings(**{"retry_rounds": 5, "retry_base_s": .001, "limit_start": 1000, "limit_max": 1000, **settings}))
    chain = [Target(Provider("p", "openai", "http://p"), "m", 1, 1)]

    async def one():
        try:
            return await router.run(chain, {"max_tokens": 5}, "r", None, False)
        except AllFailed:
            return None
    return await asyncio.gather(*(one() for _ in range(requests)))


async def test_a_long_outage_does_not_multiply_the_traffic(monkeypatch):
    provider = Pretend(down)
    await storm(monkeypatch, provider, retry_ratio=.1, retry_burst=10)
    assert 200 < provider.calls <= 200 + 10 + 200 * .1


async def test_retries_are_spread_out():
    router = Router(None, NoStore(), Settings(retry_base_s=1, retry_max_s=4))
    waits = [router.retry_wait(3) for _ in range(300)]
    assert 2 <= min(waits) < 2.3 and 3.7 < max(waits) <= 4  # 1, 2, 4 seconds, and each caller waits half to all of it


async def test_retries_keep_to_the_places_of_the_provider(monkeypatch):
    provider = Pretend(lambda n: down(n) if n % 2 else None, ms=5)
    await storm(monkeypatch, provider, requests=60, limit_start=7, limit_max=7, queue_wait_s=5, retry_burst=1000)
    assert provider.most <= 7


async def test_cancelling_the_request_cancels_the_call(monkeypatch):
    provider = Pretend(lambda n: None, ms=5000)
    task = asyncio.create_task(storm(monkeypatch, provider, requests=1))
    await asyncio.sleep(.05)
    assert provider.running == 1
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(.01)
    assert provider.running == 0


@pytest.mark.parametrize("seed", range(6))
async def test_random_trouble_never_breaks_the_limits(monkeypatch, seed):
    """A small storm of every kind of failure. Limits must hold whatever the order is."""
    rng = random.Random(seed)
    kinds = [ProviderError("http_500", ""), ProviderError("rate_limited", "", retry_after=.002), ProviderError("network", ""),
             ProviderError("timeout", ""), None, None]
    provider = Pretend(lambda _: rng.choice(kinds), ms=1)
    results = await storm(monkeypatch, provider, requests=100, max_attempts=3, retry_ratio=1, retry_burst=100)
    for r in filter(None, results):
        attempts = r[1]
        assert len(attempts) <= 3 and attempts[-1]["outcome"] == "ok"
        assert "timeout" not in [a["outcome"] for a in attempts]  # after an unclear end this provider is not asked again
