"""The planner against cases with a known answer, the design studio and the reliability targets."""
import asyncio
import random
import time

import httpx
import numpy as np

from tests.test_workspaces import open_console, saved  # noqa: F401
from workspaces.planner import Line, Rules, plan, survival_times

RULES = Rules(attempt_timeout_ms=2000, deadline_ms=10000, hedge_min_ms=100, hedge_ratio=.1)
LINES = [Line("a", .003, .001), Line("b", .001, .0002)]


def log(minutes, a, b=lambda m: ("ok", 200)):
    """50 requests a minute. Line a is always asked, line b too, in requests of its own."""
    return [{"at_ms": m * 60000 + i, "main": True, "attempts": [[name, *f(m), 0]]}
            for m in range(minutes) for i in range(50) for name, f in (("a", a), ("b", b))]


def pick(result, order, hedge=False):
    return next(d for d in result["designs"] if d["order"] == order and d["hedge"] == hedge)


def test_failures_at_different_times_are_covered_by_a_backup():
    r = plan(LINES, log(40, lambda m: ("http_503", 50) if m % 4 == 0 else ("ok", 100)), ((0, 1), False), RULES, 3000)
    assert abs(pick(r, [0])["answered"] - .75) < .04
    assert pick(r, [0, 1])["answered"] > .998
    assert r["designs"][r["current"]]["order"] == [0, 1]
    # A quarter of the answers come from the cheaper line.
    assert abs(pick(r, [0, 1])["usd_per_1000"] - (.75 * 3 + .25 * 1)) < .15


def test_an_outage_of_both_lines_together_stays_together():
    def both(m):
        return ("http_503", 50) if m % 4 == 0 else ("ok", 100)
    r = plan(LINES, log(40, both, both), ((0, 1), False), RULES, 3000)
    # Treated as independent, a backup would promise 94%. The truth is 75%.
    assert .72 < pick(r, [0, 1])["answered"] < .80


def test_overtaken_calls_do_not_make_a_line_look_fast():
    rng = random.Random(4)
    true = [rng.expovariate(1 / 300) for _ in range(6000)]
    ended, running = [t for t in true if t <= 500], [500.0 for t in true if t > 500]
    times = survival_times(np.array(ended), np.array(running), np.random.default_rng(1).random(6000))
    assert abs(np.median(times) - 300 * np.log(2)) < 12
    assert abs((times >= 499).mean() - np.exp(-500 / 300)) < .02      # as many slow ones as there really were
    assert np.mean(np.array(ended) >= 499) < .01                        # what the log alone would suggest


def test_hedging_pays_a_little_for_a_shorter_tail():
    rng = random.Random(1)
    r = plan(LINES, log(40, lambda m: ("ok", 1800 if rng.random() < .05 else 100)), ((0, 1), False), RULES, 1000)
    plain, hedged = pick(r, [0, 1]), pick(r, [0, 1], True)
    assert plain["p99"] >= 1700 and hedged["p99"] < 400
    assert 0 < hedged["extra_calls"] < .08 and hedged["good"] > .99 > plain["good"]


def test_a_line_that_is_down_costs_no_time():
    r = plan(LINES, log(10, lambda m: ("ok", 100)), ((0, 1), False), RULES, 3000, down=["a"])
    assert pick(r, [0])["answered"] == 0 and pick(r, [0, 1])["p50"] == 200


async def test_design_studio_measures_and_compares(open_console):
    me = await open_console()
    route = (await me("GET", "/routes"))[0]
    empty = await me("GET", f"/designs/{route['id']}")
    assert empty["designs"] == [] and empty["requests"] == 0
    done = await me("POST", f"/designs/{route['id']}/measure")
    assert done["calls"] == 120 and done["answered"] == 120 and done["cost_usd"] > 0
    d = await me("GET", f"/designs/{route['id']}")
    assert all(line["enough"] for line in d["lines"]) and len(d["designs"]) == 27  # 3 + 6 x 2 + 6 x 2
    assert d["designs"][d["current"]]["order"] == [0, 1, 2]
    dead = await me("GET", f"/designs/{route['id']}?down=Gemini%203.8%20Flash/simulated")
    assert next(x for x in dead["designs"] if x["order"] == [0])["answered"] == 0
    assert await me("GET", "/requests") == []  # test calls do not appear among the users' requests
    other = await open_console()
    await other("GET", f"/designs/{route['id']}", expect=404)


async def test_error_budget_counts_blames_and_freezes(open_console):
    me = await open_console()
    key, route = await me.key(rpm=600), (await me("GET", "/routes"))[0]
    await me("PUT", f"/objectives/{route['id']}", {"good_pct": 90, "within_ms": 5000, "days": 7})
    for _ in range(9):
        await asyncio.gather(*(me.chat(key) for _ in range(10)))
    health = (await me("GET", "/objectives"))[0]
    for _ in range(20):
        if (health := (await me("GET", "/objectives"))[0])["health"]["total"] == 90:
            break
        await asyncio.sleep(.1)
    assert health["health"]["state"] == "ok" and health["health"]["used"] == 0 and health["causes"] == []
    for slot in ("alpha", "beta", "gamma"):
        await me("PUT", f"/lab/{slot}", {"mode": "error"})
    await asyncio.gather(*(me.chat(key) for _ in range(20)))
    for _ in range(30):
        h = (await me("GET", "/objectives"))[0]
        if h["health"]["total"] == 110:
            break
        await asyncio.sleep(.1)
    assert h["health"]["bad"] == 20 and abs(h["health"]["used"] - 20 / 11) < .01 and h["health"]["state"] == "used_up"
    assert sum(c["count"] for c in h["causes"]) == 20
    target = route["targets"][1]
    refused = await me("POST", f"/routes/{route['id']}/release", {"target": target}, expect=409)
    assert "error budget" in refused["error"]["message"]
    await me("DELETE", f"/objectives/{route['id']}")
    await me("POST", f"/routes/{route['id']}/release", {"target": target})


async def test_fast_burn_sends_an_alert(open_console, stack, api):
    me = await open_console()
    key, route = await me.key(rpm=600), (await me("GET", "/routes"))[0]
    await me("PUT", f"/objectives/{route['id']}", {"good_pct": 99, "within_ms": 5000, "days": 28})
    await me("POST", "/alerts", {"rule": "burn", "service": "test", "url": f"{stack['sim']}/hooks/burn"})
    for slot in ("alpha", "beta", "gamma"):
        await me("PUT", f"/lab/{slot}", {"mode": "error"})
    await asyncio.gather(*(me.chat(key) for _ in range(25)))
    for _ in range(60):
        texts = [h["text"] for h in (await api.c.get(f"{stack['sim']}/hooks")).json()]
        if found := [t for t in texts if "error budget" in t]:
            break
        await asyncio.sleep(.1)
    assert "100 times too fast" in found[0]


async def test_known_keys_keep_working_without_the_database():
    from sqlalchemy.exc import OperationalError

    from gateway.config import Team
    from gateway.main import ApiError
    from workspaces import service as s

    class Broken(s.Service):
        def __init__(self):
            self.teams, self.Refused, self.away, self.store = {}, ApiError, False, SameVersion()

        async def _load_team(self, condition, workspace_id):
            if self.away:
                raise OperationalError("select", {}, OSError("no route to host"))
            return s.Known(Team("key 1", 10, 10, 1.0), "w1", "v1", time.monotonic() + s.KEEP_S)

    class SameVersion:
        async def settings_version(self, workspace_id):
            return "v1"
    service = Broken()
    known = await service._team(None, "gw_a")
    service.away = True
    service.teams["gw_a"].until = time.monotonic() - 60                 # it has to be read again
    assert await service._team(None, "gw_a") is known
    for key, age in (("gw_new", None), ("gw_a", s.STALE_S + 60)):       # never seen, or too long ago
        if age:
            service.teams[key].until -= age
        try:
            await service._team(None, key)
            raise AssertionError("the key was accepted")
        except ApiError as e:
            assert e.status == 503


async def test_a_change_on_one_gateway_reaches_the_other(stack, open_console):
    me = await open_console()
    key = await me.key()
    body = {"model": "main", "messages": [{"role": "user", "content": "hi"}]}
    async with httpx.AsyncClient(base_url=stack["gw"][1], headers={"authorization": f"Bearer {key}"}, timeout=20) as other:
        assert (await other.post("/v1/chat/completions", json=body)).status_code == 200
        await me("DELETE", f"/keys/{(await me('GET', '/keys'))[0]['id']}")
        await asyncio.sleep(1.2)  # the other copy compares the version once a second
        assert (await other.post("/v1/chat/completions", json=body)).status_code == 401


async def test_settings_that_change_while_they_are_read_are_not_kept():
    from workspaces import service as s

    class Store:
        version = "v1"

        async def settings_version(self, workspace_id):
            return self.version

    class Quick(s.Service):
        def __init__(self):
            self.store, self.spaces, self.reads = Store(), {}, 0

        async def ready_providers(self, workspace_id):
            return {}

        async def one(self, query):
            self.reads += 1
            if self.reads == 1:
                self.store.version = "v2"  # someone saves a change right now
            return {"keep_text": self.reads > 1}

        async def rows(self, query):
            return []
    service = Quick()
    assert not (await service.space("w")).keep_text
    assert (await service.space("w")).keep_text       # the old answer was not trusted
    for _ in range(5):
        await service.space("w")
    assert service.reads == 2                         # and now nothing is read again


async def test_one_outage_is_one_event(open_console):
    """While a provider is down, its closed line is tested again and again. That is no news."""
    me = await open_console()
    key = await me.key()

    async def events(kind):
        return [e for e in await me("GET", "/events") if e["kind"] == kind]
    await me("PUT", "/lab/alpha", {"mode": "error"})
    for _ in range(40):
        await me.chat(key)
        await asyncio.sleep(.05)
    assert len(await events("line_closed")) == 1 and not await events("line_open")
    await me("PUT", "/lab/alpha", {"mode": "ok"})
    for _ in range(80):
        await me.chat(key)
        await asyncio.sleep(.05)
        if await events("line_open"):
            break
    assert len(await events("line_open")) == 1 and len(await events("line_closed")) == 1
