import asyncio
import json

import pytest

from gateway.privacy import Masker, StreamRestorer, verhoeff

from test_gateway import attempts, parse

# 2345 6789 0124 is a made-up number that passes the checksum
TEXT = "I am ravi@example.in, Aadhaar 2345 6789 0124, PAN ABCPE1234F, phone +91 98765 43210"
SECRETS = ["ravi@example.in", "2345 6789 0124", "ABCPE1234F", "98765 43210"]


def user(text):
    return [{"role": "user", "content": text}]


# ---- hedging
async def test_slow_provider_is_overtaken(api):
    await api.sim("alpha", mode="hang")
    r = await api.ask(model="hedged")
    assert attempts(r) == [("alpha/a", "overtaken"), ("beta/b", "ok")]
    assert r.elapsed.total_seconds() < 0.6  # the timeout is 1 s
    assert r.json()["gateway"]["attempts"][0]["ms"] >= 100  # 100 ms is the lowest delay


async def test_hedging_does_not_hide_a_hang_from_the_breaker(api):
    await api.sim("alpha", mode="hang")
    for _ in range(3):
        await api.ask(model="hedged")
    await asyncio.sleep(0.1)
    assert (await api.status())[0]["alpha/a"] == "open"


async def test_probe_that_loses_the_race_still_closes_the_breaker(api):
    """A provider that is now slower but works must come back."""
    await api.sim("alpha", mode="error")
    for _ in range(3):
        await api.ask()
    await api.sim("alpha", mode="ok", latency_ms=600)
    await asyncio.sleep(1.1)
    assert attempts(await api.ask(model="hedged")) == [("alpha/a", "still_checking"), ("beta/b", "ok")]
    await asyncio.sleep(0.7)
    assert (await api.status())[0]["alpha/a"] == "closed"


async def test_both_calls_of_a_hedge_are_paid_for(api):
    await api.sim("alpha", mode="hang")
    r = await api.ask(model="hedged")
    u, est_in = r.json()["usage"], len("hello") // 3 + 1 + 4
    want = u["prompt_tokens"] * 10 + u["completion_tokens"] * 100 + est_in * 100
    team = (await api.status())[1]["big"]
    assert round(team["spent_usd"] * 1e6) == want and team["held_usd"] == 0
    assert round(r.json()["gateway"]["cost_usd"] * 1e6) == want


async def test_hedged_stream_has_one_voice(api):
    await api.sim("alpha", mode="hang")
    _, words = parse((await api.ask(model="hedged", stream=True)).text)
    assert "from beta" in words and "alpha" not in words


# ---- cache
async def test_identical_requests_share_one_call_across_gateways(api):
    await api.sim("beta", latency_ms=200)
    rs = await asyncio.gather(*[api.ask(model="cached", gw=i % 2) for i in range(100)])
    assert all(r.status_code == 200 for r in rs)
    assert len({r.json()["choices"][0]["message"]["content"] for r in rs}) == 1
    assert (await api.sim("beta"))["calls"] == 1


async def test_cache_is_private_to_a_team_and_to_the_question(api):
    await api.ask(model="cached")
    await api.ask(model="cached", key="small")
    await api.ask(model="cached", messages=user("other"))
    await api.ask(model="cached", temperature=1)
    assert (await api.sim("beta"))["calls"] == 4
    r = await api.ask(model="cached", stream=True)
    assert r.headers["x-gateway-cache"] == "hit" and "from beta" in parse(r.text)[1]


async def test_waiters_do_not_queue_up_behind_failures(api):
    await api.sim("beta", mode="hang")
    loop = asyncio.get_running_loop()
    t = loop.time()
    rs = await asyncio.gather(*[api.ask(model="cached") for _ in range(20)])
    assert all(r.status_code == 503 for r in rs) and loop.time() - t < 3.5
    assert (await api.sim("beta", mode="ok"))["calls"] > 1


# ---- personal data
@pytest.mark.parametrize("stream", [False, True])
async def test_provider_never_sees_personal_data(api, stream):
    r = await api.ask(key="masked", messages=user(TEXT), stream=stream)
    answer = parse(r.text)[1] if stream else r.json()["choices"][0]["message"]["content"]
    seen = (await api.sim("alpha"))["last_prompt"]
    assert "[AADHAAR_1]" in seen and not any(x in seen for x in SECRETS)
    assert all(x in answer for x in SECRETS)


async def test_two_people_share_a_cached_answer_but_see_their_own_data(api, stack):
    a = await api.ask(model="cached", key="masked", messages=user("write to ravi@example.in"))
    b = await api.ask(model="cached", key="masked", messages=user("write to sita@example.in"))
    assert (await api.sim("beta"))["calls"] == 1 and b.headers["x-gateway-cache"] == "hit"
    assert "ravi@" in a.text and "sita@" in b.text and "ravi@" not in b.text
    stored = "".join(stack["redis"].get(k) or "" for k in stack["redis"].scan_iter("cache:*"))
    assert "[EMAIL_1]" in stored and "@example" not in stored


def test_ordinary_numbers_are_left_alone():
    text = "Order 234567890123 of 2026, total 1234567, id 4111111111111112"
    assert not verhoeff("234567890123")
    assert Masker().hide(user(text))[0]["content"] == text


def test_restore_works_for_every_way_a_stream_can_be_split():
    m = Masker()
    masked = m.hide(user(TEXT + " [not a marker] a[0]"))[-1]["content"]
    for size in range(1, 30):
        r = StreamRestorer(m)
        out = "".join(r.feed(masked[i:i + size]) for i in range(0, len(masked), size)) + r.flush()
        assert out == TEXT + " [not a marker] a[0]"


def test_marker_typed_by_the_user_is_not_confused():
    m = Masker()
    masked = m.hide(user("[EMAIL_1] and a@b.co"))[-1]["content"]
    assert masked == "[EMAIL_1] and [EMAIL_2]" and m.restore(masked) == "[EMAIL_1] and a@b.co"
