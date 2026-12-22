import asyncio
import gc

import httpx

from gateway.config import Provider, Settings, Target, Team
from gateway.learner import Learner, kind_of
from gateway.limiter import BATCH, INTERACTIVE, Limiter
from gateway.router import LiveStream

from test_gateway import attempts


def limiter(**kw):
    return Limiter(Settings(**{"limit_start": 4, **kw}))


# ---- places and priorities
async def test_interactive_goes_before_batch_that_waited_longer():
    lim, order = limiter(limit_start=1), []
    held = lim.try_enter(INTERACTIVE)

    async def job(name, priority):
        slot = await lim.enter(priority, 5)
        order.append(name)
        slot.release()
    tasks = [asyncio.create_task(job("batch", BATCH))]
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(job("live", INTERACTIVE)))
    await asyncio.sleep(0)
    held.release()
    await asyncio.gather(*tasks)
    assert order == ["live", "batch"] and lim.in_use == 0


async def test_batch_leaves_places_free_for_interactive():
    lim = limiter()
    assert [bool(lim.try_enter(BATCH)) for _ in range(4)] == [True, True, True, False]
    assert lim.try_enter(INTERACTIVE)


async def test_no_place_is_lost_when_waiters_give_up_or_are_cancelled():
    lim = limiter(limit_start=2)
    held = [lim.try_enter(INTERACTIVE) for _ in range(2)]
    waiters = [asyncio.create_task(lim.enter(INTERACTIVE, 0.02 + i * 0.001)) for i in range(20)]
    await asyncio.sleep(0.03)
    for h in held:
        h.release()
    waiters[-1].cancel()
    for r in await asyncio.gather(*waiters, return_exceptions=True):
        if r and not isinstance(r, BaseException):
            r.release()
    assert lim.in_use == 0 and lim.try_enter(INTERACTIVE)


async def test_stream_that_is_never_read_gives_its_place_back():
    lim = limiter()

    async def gen():
        yield 1
    s = LiveStream(gen(), lim.try_enter(INTERACTIVE))
    assert lim.in_use == 1
    del s
    gc.collect()
    assert lim.in_use == 0


def test_limit_grows_when_needed_and_shrinks_on_slowness_or_loss():
    lim = limiter(limit_start=20)
    for _ in range(10):
        lim.record(1.0)
    assert lim.limit == 20            # places were not all needed, so no growth
    lim.was_full = True
    for _ in range(10):
        lim.record(1.0)
    assert lim.limit == 21
    for _ in range(11):
        lim.record(3.0)
    assert lim.limit < 17             # the usual answer became 3x slower
    before = lim.limit
    for i in range(10):
        lim.record(None if i < 2 else 1.0)
    assert lim.limit < before         # 20% lost


async def test_places_are_all_returned_after_a_messy_burst(api):
    await api.sim("alpha", capacity=2, latency_ms=100)
    await asyncio.gather(*[api.ask(stream=i % 2 == 0, model="hedged") for i in range(80)])
    await api.sim("alpha", mode="error")
    await asyncio.gather(*[api.ask(stream=i % 3 == 0) for i in range(40)])
    await asyncio.sleep(1.2)
    r = await api.c.get(api.stack["gw"][0] + "/admin/status", headers={"authorization": "Bearer admin"})
    assert [t["in_use"] for t in r.json()["targets"]] == [0, 0]


# ---- learning
def test_kinds():
    ask = lambda t: kind_of([{"role": "user", "content": t}])
    assert ask("fix this python function") == "code" and ask("solve 3x = 9") == "maths"
    assert ask("Summarise this mail") == "rewrite" and ask("Hello there") == "chat"
    assert kind_of([{"role": "user", "content": "hi"}], "code") == "code"
    assert kind_of([{"role": "user", "content": "hi"}], "made-up") == "chat"


async def test_votes_move_traffic_to_the_cheap_model_only_where_it_is_good(api):
    async def round_(text, beta_good, n):
        won = 0
        for _ in range(n):
            r = await api.ask(model="auto", messages=[{"role": "user", "content": text}])
            d = r.json()
            cheap = d["model"] == "beta/b"
            won += cheap
            f = await api.c.post(api.stack["gw"][0] + "/v1/feedback", headers={"authorization": "Bearer big"},
                                 json={"id": d["id"], "good": beta_good if cheap else True})
            assert f.status_code == 200
        return won / n
    await round_("hello", True, 120)
    await round_("write python code", False, 60)
    assert await round_("hello", True, 40) > 0.8
    assert await round_("write python code", False, 40) < 0.15


async def test_one_vote_per_answer_and_only_by_the_owner(api):
    d = (await api.ask(model="auto")).json()

    async def vote(key):
        return (await api.c.post(api.stack["gw"][1] + "/v1/feedback", headers={"authorization": f"Bearer {key}"},
                                 json={"id": d["id"], "good": True})).status_code
    assert await vote("small") == 404
    assert sorted(await asyncio.gather(*[vote("big") for _ in range(10)])) == [200] + [404] * 9


async def test_learned_order_still_fails_over(api):
    for n, other in (("alpha", "beta/b"), ("beta", "alpha/a")):
        await api.sim("alpha", mode="ok")
        await api.sim("beta", mode="ok")
        await api.sim(n, mode="error")
        r = await api.ask(model="auto")
        assert r.status_code == 200 and attempts(r)[-1] == (other, "ok")
