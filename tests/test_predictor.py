"""The trained router: the exported file must say the same as the library, and a pilot must be harmless."""
import asyncio
import json
import os
import random
import subprocess
import sys

import httpx
import pytest
import yaml

from conftest import ROOT, Api, free_port, wait
from gateway.config import Provider, Target
from gateway.predictor import Predictor, features, stability

P = Provider("p", "openai", "http://p")
STRONG, MIDDLE, SMALL = Target(P, "strong", 3, 9), Target(P, "middle", 1, 3), Target(P, "small", .1, .3)
CHAIN = [STRONG, MIDDLE, SMALL]
NAMES = sorted(features([{"role": "user", "content": "x"}], 1))


def file(chances, **extra):
    """A model file that always gives the same chance to each target."""
    from math import log
    return {"schema": 1, "features": NAMES, "floor": .85, "training": {"source": "test"},
            "targets": {k: {"type": "constant", "value": log(v / (1 - v)), "calibration": [1, 0]} for k, v in chances.items()},
            "bins": {"log_chars": {"edges": [2.0, 5.0], "shares": [.2, .3, .5]}}, **extra}


def order(chances, health=None, chain=CHAIN):
    found = features([{"role": "user", "content": "hello"}], 100)
    got, _, confident = Predictor(file(chances)).order(found, chain, 100, 100, health)
    return [t.model for t in got], confident


# ---- choosing
def test_the_cheapest_likely_model_goes_first_and_the_rest_keep_their_order():
    assert order({"p/strong": .99, "p/middle": .9, "p/small": .5}) == (["middle", "strong", "small"], True)
    assert order({"p/strong": .99, "p/middle": .9, "p/small": .86}) == (["small", "strong", "middle"], True)


def test_when_unsure_the_configured_order_stays():
    assert order({"p/strong": .8, "p/middle": .7, "p/small": .6}) == (["strong", "middle", "small"], False)
    assert order({}) == (["strong", "middle", "small"], False)


def test_a_model_that_the_file_does_not_know_is_never_preferred():
    new = Target(P, "brand-new", 0, 0)
    assert order({"p/strong": .99, "p/middle": .9}, chain=[STRONG, new, MIDDLE])[0] == ["middle", "strong", "brand-new"]


def test_a_sick_provider_loses_its_place():
    chances = {"p/strong": .99, "p/middle": .95, "p/small": .5}
    assert order(chances, {"p/middle": 0.0})[0][0] == "strong"
    assert order(chances, {"p/middle": .8})[0][0] == "strong"
    assert order(chances, {"p/middle": 1.0})[0][0] == "middle"


def test_a_file_from_other_features_is_refused():
    with pytest.raises(ValueError, match="train it again"):
        Predictor(file({}, features=NAMES[1:]))
    with pytest.raises(ValueError, match="cannot read"):
        Predictor(file({}, schema=2))


def test_features_look_at_nothing_but_the_request():
    ask = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Return JSON only: 25% of 80?"}]
    f = features(ask, 100)
    assert f["json"] == f["short_answer"] == f["percent"] == f["system"] == f["question"] == 1 and f["numbers"] == 2
    assert f == features(ask, 100) and set(f) == set(NAMES)


def test_drift_is_seen():
    assert stability([.2, .3, .5], [200, 300, 500]) == pytest.approx(0)
    assert stability([.2, .3, .5], [900, 50, 50]) > .25


# ---- training
@pytest.mark.parametrize("kind", ["logistic", "lightgbm"])
def test_the_exported_file_says_the_same_as_the_library(kind):
    np = pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    pytest.importorskip("lightgbm")
    from evals import train
    rng = np.random.default_rng(1)
    x = rng.normal(size=(400, len(NAMES)))
    y = (x[:, 0] + x[:, 3] * x[:, 5] + rng.normal(size=400) > 0).astype(float)
    exported, _ = train.fit(kind, x, y, [f"f{i % 10}" for i in range(400)], NAMES, 7)
    ours = Predictor({**file({}), "targets": {"t": exported}})
    library = train._raw(kind, train.KINDS[kind](7).fit(x, y), x)
    assert [ours.raw("t", list(r)) for r in x] == pytest.approx(list(library), abs=1e-6)


def test_held_out_chances_come_from_other_families():
    """The label is only the name of the family. Whoever learns it by heart must fail on a family he has not seen."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    from evals import train
    families = [f"f{i // 20:02}" for i in range(400)]
    rng = np.random.default_rng(3)
    lucky = {f: rng.random() < .5 for f in set(families)}
    x = np.array([[float(f == g) for g in sorted(set(families))] for f in families])
    y = np.array([float(lucky[f]) for f in families])
    _, chances = train.fit("logistic", x, y, families, [], 7)
    assert train.judge(chances, y)["brier"] > .2  # guessing gives about .25; a leak would give almost 0


async def test_training_on_a_simulated_run(tmp_path):
    pytest.importorskip("sklearn")
    pytest.importorskip("lightgbm")
    from evals import dataset, generate, runs, train
    from evals.collect import collect
    from evals.simulated import MODELS, Simulated
    data = dataset.load(generate.PATH)
    log = runs.Log.open(tmp_path / "run.jsonl", runs.header(data, data.tasks, MODELS, "simulation", 7))
    await collect(log, data.tasks, MODELS, Simulated(data.tasks, 7), max_usd=5, max_requests=10_000)
    log.close()
    real = train.build

    async def quick(*a, **k):
        return await real(*a, repeats=2, **k)
    train.build = quick
    try:
        model, result = await train.train(runs.read(tmp_path / "run.jsonl"), data)
    finally:
        train.build = real
    published = json.loads((runs.HERE / "baselines" / "trained-v2.json").read_text())
    assert result["trained"]["winner"] == published["trained"]["winner"]
    for name in ("logistic", "lightgbm"):
        assert result["policies"][name]["quality"] == pytest.approx(published["policies"][name]["quality"], abs=.02)
    assert result["policies"]["lightgbm"]["usd_per_1000"] < result["policies"]["strongest"]["usd_per_1000"]
    assert not {"category", "difficulty", "family", "reference"} & set(model["features"])


# ---- next to live traffic
@pytest.fixture(scope="module")
def flown(stack, tmp_path_factory):
    d = tmp_path_factory.mktemp("pilot")
    (d / "model.json").write_text(json.dumps(file({"alpha/a": .99, "beta/b": .95})))
    raw = yaml.safe_load(open(f"{ROOT}/tests/config.yaml"))
    raw["settings"].update(predictor_file=str(d / "model.json"), predict_shadow=["demo"], predict_canary={"hedged": .5}, hedge_routes=[], predict_slow_s=1)
    (d / "config.yaml").write_text(yaml.safe_dump(raw))
    port = free_port()
    env = {**os.environ, "GATEWAY_CONFIG": str(d / "config.yaml"), "REDIS_URL": stack["redis_url"], "ADMIN_KEY": "admin",
           "SIM_ALPHA_URL": f"{stack['sim']}/alpha", "SIM_BETA_URL": f"{stack['sim']}/beta", "K_BIG": "big", "K_SMALL": "small", "K_SLOW": "slow",
           "K_MASK": "masked", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "--log-level", "warning", "--port", str(port), "--factory", "gateway.main:create_app"], cwd=ROOT, env=env)
    try:
        wait(f"http://127.0.0.1:{port}/readyz")
        yield {**stack, "gw": [f"http://127.0.0.1:{port}"]}
    finally:
        proc.terminate()


@pytest.fixture
async def pilot(flown):
    flown["redis"].flushall()
    async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=100)) as c:
        a = Api(flown, c)
        for n in ("alpha", "beta"):
            await a.sim(n, mode="ok", latency_ms=2, calls=0, slow_every=0, capacity=0)
        yield a


async def state(a):
    await asyncio.sleep(.1)
    return (await a.c.get(a.stack["gw"][0] + "/admin/predictor", headers={"authorization": "Bearer admin"})).json()


async def vote(a, r, good):
    return (await a.c.post(a.stack["gw"][0] + "/v1/feedback", headers={"authorization": "Bearer big"}, json={"id": r.json()["id"], "good": good})).status_code


async def test_shadow_changes_nothing_and_calls_nobody_extra(pilot):
    rs = await asyncio.gather(*(pilot.ask() for _ in range(20)))
    assert {r.json()["model"] for r in rs} == {"alpha/a"}  # the predictor would have taken beta
    assert (await pilot.sim("alpha"))["calls"] == 20 and (await pilot.sim("beta"))["calls"] == 0
    route = (await state(pilot))["routes"]["demo"]
    assert route["requests"] == 20 and route["same_choice"] == 0 and route["would_save_usd"] > 0 and "canary" not in route


async def test_votes_are_compared_with_what_was_expected(pilot):
    for good in (True, True, False):
        assert await vote(pilot, await pilot.ask(), good) == 200
    seen = (await state(pilot))["routes"]["demo"]
    assert seen["votes"]["vote:alpha/a"] == {"votes": 3, "good_share": .667, "expected_share": .99} and seen["voted_share"] == 1


async def test_a_canary_takes_its_share_and_a_user_stays_on_one_side(pilot):
    rs = []
    for _ in range(4):  # 20 at once, so that nobody has to give way to a full provider
        rs += await asyncio.gather(*(pilot.ask(model="hedged", user=f"u{i}") for i in range(20)))
    sides = {}
    for i, r in enumerate(rs):
        sides.setdefault(i % 20, set()).add((r.headers["x-gateway-predictor"], r.json()["model"]))
    assert all(len(s) == 1 for s in sides.values())
    assert set().union(*sides.values()) == {("old", "alpha/a"), ("new", "beta/b")}


async def test_a_bad_canary_is_taken_off_by_itself(pilot):
    await pilot.sim("beta", mode="error")
    for i in range(12):
        rs = await asyncio.gather(*(pilot.ask(model="hedged") for _ in range(20)))
        assert {r.status_code for r in rs} == {200}  # the old order stands behind it, so nobody loses an answer
        if (await state(pilot))["routes"]["hedged"]["canary"]["state"] == "taken off":
            break
    else:
        pytest.fail("the canary is still running")
    before = (await pilot.sim("beta"))["calls"]
    rs = await asyncio.gather(*(pilot.ask(model="hedged") for _ in range(20)))
    assert {r.json()["model"] for r in rs} == {"alpha/a"} and (await pilot.sim("beta"))["calls"] == before


async def test_poor_votes_take_it_off_too(pilot):
    rng = random.Random(1)
    for _ in range(15):
        rs = await asyncio.gather(*(pilot.ask(model="hedged") for _ in range(20)))
        await asyncio.sleep(.05)
        await asyncio.gather(*(vote(pilot, r, r.json()["model"] == "alpha/a" or rng.random() < .3) for r in rs))
        if (await state(pilot))["routes"]["hedged"]["canary"]["state"] == "taken off":
            return
    pytest.fail("the canary is still running")


async def test_without_a_file_there_is_no_predictor(api):
    r = await api.c.get(api.stack["gw"][0] + "/admin/predictor", headers={"authorization": "Bearer admin"})
    assert r.status_code == 404
    assert "x-gateway-predictor" not in (await api.ask()).headers
