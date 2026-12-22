import asyncio
import json


def attempts(r):
    return [(a["target"], a["outcome"]) for a in r.json()["gateway"]["attempts"]]


# ---- basics
async def test_answers_and_charges_real_usage(api):
    r = await api.ask()
    d = r.json()
    assert r.status_code == 200 and d["model"] == "alpha/a"
    u = d["usage"]
    want = u["prompt_tokens"] * 100 + u["completion_tokens"] * 1000
    team = (await api.status())[1]["big"]
    assert round(team["spent_usd"] * 1e6) == want
    assert team["held_usd"] == 0


async def test_bad_key_wrong_route_and_unknown_field(api):
    assert (await api.ask(key="nope")).status_code == 401
    assert (await api.ask(key="slow", model="private")).status_code == 404
    r = await api.ask(seed=1)
    assert r.status_code == 400 and "seed" in r.json()["error"]["message"]


# ---- failover
async def test_outage_moves_to_backup(api):
    await api.sim("alpha", mode="error")
    r = await api.ask()
    assert r.status_code == 200
    assert attempts(r) == [("alpha/a", "http_503"), ("beta/b", "ok")]


async def test_hang_moves_to_backup(api):
    await api.sim("alpha", mode="hang")
    assert attempts(await api.ask()) == [("alpha/a", "timeout"), ("beta/b", "ok")]


async def test_callers_mistake_is_not_retried_elsewhere(api):
    await api.sim("alpha", mode="badrequest")
    for _ in range(6):
        assert (await api.ask()).status_code == 400
    assert (await api.sim("beta"))["calls"] == 0
    assert (await api.status())[0]["alpha/a"] == "closed"


async def test_everything_down_returns_money(api):
    for n in ("alpha", "beta"):
        await api.sim(n, mode="error")
    r = await api.ask()
    assert r.status_code == 503 and len(r.json()["error"]["attempts"]) == 2
    team = (await api.status())[1]["big"]
    assert team["spent_usd"] == team["held_usd"] == 0


# ---- circuit breaker
async def test_breaker_opens_on_both_gateways_then_recovers(api):
    await api.sim("alpha", mode="error")
    for _ in range(3):
        await api.ask(gw=0)
    # The second gateway never saw a failure, but it shares the state.
    assert attempts(await api.ask(gw=1))[0] == ("alpha/a", "breaker_open")
    await api.sim("alpha", mode="ok")
    await asyncio.sleep(1.1)
    assert attempts(await api.ask(gw=1)) == [("alpha/a", "ok")]
    assert (await api.status())[0]["alpha/a"] == "closed"


async def test_only_one_probe_goes_through(api):
    await api.sim("alpha", mode="error")
    for _ in range(3):
        await api.ask()
    await asyncio.sleep(1.1)
    before = (await api.sim("alpha", mode="error", latency_ms=300))["calls"]
    rs = await asyncio.gather(*[api.ask(gw=i % 2) for i in range(50)])
    assert all(r.status_code == 200 for r in rs)
    assert (await api.sim("alpha"))["calls"] - before == 1


async def test_retry_after_opens_breaker_at_once(api):
    await api.sim("alpha", mode="ratelimit")
    await api.ask()
    assert (await api.status())[0]["alpha/a"] == "open"


# ---- limits
async def test_rate_limit_is_exact_across_two_gateways(api):
    rs = await asyncio.gather(*[api.ask(key="slow", gw=i % 2) for i in range(60)])
    codes = [r.status_code for r in rs]
    assert codes.count(200) == 5 and codes.count(429) == 55
    assert all(int(r.headers["retry-after"]) >= 1 for r in rs if r.status_code == 429)


async def test_budget_is_never_crossed_under_a_burst(api):
    await api.sim("alpha", latency_ms=300)
    # Worst case per request is about $0.10, so about 10 fit in $1.10 at the same moment.
    rs = await asyncio.gather(*[api.ask(key="small", gw=i % 2) for i in range(200)])
    codes = [r.status_code for r in rs]
    # Overload control may also turn some away (503). What matters is that the budget holds.
    assert set(codes) <= {200, 402, 503} and codes.count(200) >= 5 and 402 in codes
    team = (await api.status())[1]["small"]
    assert 0 < team["spent_usd"] <= 1.10 and team["held_usd"] == 0


async def test_hold_of_a_crashed_gateway_expires(api, stack):
    from redis.asyncio import Redis
    from gateway.config import Settings, Team
    from gateway.store import Store
    port = stack["redis"].connection_pool.connection_kwargs["port"]
    s = Store(Redis(port=port, decode_responses=True), Settings())
    t = Team("crash", 10, 10, 1.0)
    assert (await s.open(t, "m", "a", 1, 900_000, 0.2))[0] == 1
    assert await s.open(t, "m", "b", 1, 900_000, 5) == [2, 0, 900_000]
    await asyncio.sleep(0.3)
    # The provider may have written the answer before the crash and will charge for it, so the hold is
    # charged in full. Giving it back could cross the budget, see spec/Budget.tla.
    assert await s.open(t, "m", "c", 1, 900_000, 5) == [2, 900_000, 0]
    assert await s.open(t, "m", "d", 1, 100_000, 5) == [1, 8]  # refused requests did not use the rate limit
    await s.close(t, "m", "a", 0, 300_000)                     # not dead after all, only slow: not counted twice
    await s.close(t, "m", "d", 0, 50_000)
    assert await s.r.get("budget:{crash}:m:spent") == "950000"
    await s.r.aclose()


# ---- streaming
def parse(text):
    ev = [json.loads(x[6:]) for x in text.split("\n\n") if x.startswith("data: {")]
    words = "".join(c["delta"].get("content", "") for e in ev for c in e.get("choices", []))
    return ev, words


async def test_stream_fails_over_before_first_word(api):
    await api.sim("alpha", mode="error")
    r = await api.ask(stream=True)
    ev, words = parse(r.text)
    assert "from beta" in words and r.text.endswith("data: [DONE]\n\n")
    assert ev[-1]["usage"]["completion_tokens"] > 0


async def test_stream_cut_midway_reports_error_and_never_mixes_answers(api):
    await api.sim("alpha", mode="cut")
    r = await api.ask(stream=True)
    ev, words = parse(r.text)
    assert ev[-1]["error"]["code"] == "cut_off" and "[DONE]" not in r.text
    assert "beta" not in words and (await api.sim("beta"))["calls"] == 0


async def test_client_leaving_mid_stream_still_settles(api, stack):
    async with api.c.stream("POST", stack["gw"][0] + "/v1/chat/completions",
                            headers={"authorization": "Bearer big"},
                            json={"model": "demo", "stream": True,
                                  "messages": [{"role": "user", "content": "x " * 60}]}) as r:
        n = 0
        async for _ in r.aiter_lines():
            n += 1
            if n > 6:
                break
    await asyncio.sleep(0.5)
    team = (await api.status())[1]["big"]
    assert team["held_usd"] == 0 and team["spent_usd"] > 0


async def test_metrics_page(api, stack):
    await api.ask()
    text = (await api.c.get(stack["gw"][0] + "/metrics")).text
    assert 'gateway_requests_total{route="demo",status="ok",team="big"}' in text
    assert 'gateway_breaker_state{target="alpha/a"} 0.0' in text


async def test_a_free_model_gives_its_hold_back(stack, api):
    """Minus zero is written "-0" by Lua, and Redis does not take that for a number."""
    from redis.asyncio import Redis

    from gateway.config import Settings, Team
    from gateway.store import Store
    redis = Redis.from_url(stack["redis_url"], decode_responses=True)
    store, team = Store(redis, Settings()), Team("free", 10, 1000, 5)
    await store.open(team, "2026-12", "one", 10, 0, 60)
    await store.close(team, "2026-12", "one", 0, 0)
    assert await redis.hgetall("budget:{free}:2026-12:holds") == {"_total": "0"}
    await redis.aclose()
