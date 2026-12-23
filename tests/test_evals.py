"""The routing evaluation: money can never run away, a paid answer is never asked for twice,
and simulated numbers are never shown as real ones. Nothing here leaves this machine."""
import asyncio
import json
import random
import socket

import pytest
from aiohttp import web

from evals import dataset, grading, live, policies, report, runs
from evals.collect import collect
from evals.live import Refused, load_models, plan
from evals.simulated import MODELS, Simulated
from gateway.config import Provider, Target

TASKS = dataset.load()


def header(tasks=TASKS.tasks, models=MODELS, source="simulation"):
    return runs.header(TASKS, tasks, models, source, seed=7)


async def simulate(path, tasks=TASKS.tasks, max_usd=5.0, max_requests=10_000, backend=None, **kw):
    log = runs.Log.open(path, header(tasks))
    try:
        return await collect(log, tasks, MODELS, backend or Simulated(tasks), max_usd=max_usd, max_requests=max_requests, **kw)
    finally:
        log.close()


# ---- dataset
def test_the_fixture_is_valid_and_covers_every_category():
    assert {t.category for t in TASKS.tasks} == set(dataset.CATEGORIES)
    assert len({t.id for t in TASKS.tasks}) == len(TASKS.tasks) >= 60
    for t in TASKS.tasks:  # a reference that fails its own check would call every model wrong
        if t.method != "human":
            assert grading.grade(t, grading.sample_answer(t)), t.id
            assert not grading.grade(t, "I am not sure."), t.id


def test_bad_datasets_are_refused(tmp_path):
    lines = dataset.PATH.read_text().splitlines()
    twice = tmp_path / "twice.jsonl"
    twice.write_text("\n".join(lines + [lines[1]]))
    with pytest.raises(dataset.Invalid, match="duplicate id"):
        dataset.load(twice)
    task = json.loads(lines[1])
    for change, words in (({"category": "poetry"}, "category"), ({"grading": {"method": "run_code"}}, "method"), ({"family": ""}, "family")):
        bad = tmp_path / "bad.jsonl"
        bad.write_text(lines[0] + "\n" + json.dumps({**task, **change}))
        with pytest.raises(dataset.Invalid, match=words):
            dataset.load(bad)


def test_a_family_is_never_on_both_sides():
    for seed in range(20):
        train, test = dataset.split(TASKS.tasks, seed)
        assert not {t.family for t in train} & {t.family for t in test}
        assert {t.category for t in test} == set(dataset.CATEGORIES)
        assert len(train) + len(test) == len(TASKS.tasks)


def test_references_of_code_tasks_are_what_python_really_prints():
    """Runs the snippets of this repository, never text from a model."""
    checked = 0
    for t in TASKS.tasks:
        if "```python" in t.input and t.family.startswith("code-output"):
            out = []
            exec(t.input.split("```python\n")[1].split("```")[0], {"print": lambda *a: out.append(" ".join(map(str, a)))})
            assert "\n".join(out) == t.reference, t.id
            checked += 1
    assert checked >= 6


@pytest.mark.parametrize("method,reference,good,bad", [
    ("exact", "yes", "Yes.", "yes and no"),
    ("number", "1250", "The total is 1,250.", "1,250 or 1,300"),
    ("number", "0.1", "0.10", "10"),
    ("json", {"a": [1, 2]}, '```json\n{"a": [1, 2]}\n```', '{"a": [2, 1]}'),
    ("choice", "refund", "Refund", "refund or delivery"),
])
def test_checks(method, reference, good, bad):
    options = {"options": ["refund", "delivery"]} if method == "choice" else {}
    t = dataset.Task("x", "f", "support", "easy", "q", reference, {"method": method, **options})
    assert grading.grade(t, good) and not grading.grade(t, bad)


# ---- money
async def test_the_budget_holds_the_worst_case_before_anything_is_sent(tmp_path):
    sent = []

    class Counting(Simulated):
        async def call(self, target, request):
            sent.append(target.id)
            await asyncio.sleep(0.005)
            return await super().call(target, request)
    result = await simulate(tmp_path / "r.jsonl", max_usd=0.004, backend=Counting(TASKS.tasks), concurrency=8)
    log = runs.read(tmp_path / "r.jsonl")
    assert result["stopped"] == "budget" and 0 < len(sent) < len(TASKS.tasks) * 3
    assert log.committed_micro <= 4000

    # The end can look fine although too much was promised on the way, so look at every step.
    steps, highest = runs.Log(log.header), 0
    for line in (tmp_path / "r.jsonl").read_text().splitlines()[1:]:
        steps._apply(json.loads(line))
        highest = max(highest, steps.committed_micro)
    assert 3000 < highest <= 4000


async def test_the_request_limit_counts_retries(tmp_path):
    class Busy(Simulated):
        async def call(self, target, request):
            raise live.ProviderError("rate_limited", "slow down", retry_after=0)
    result = await simulate(tmp_path / "r.jsonl", TASKS.tasks[:5], backend=Busy(TASKS.tasks), max_requests=7, retries=2, wait_s=0)
    log = runs.read(tmp_path / "r.jsonl")
    assert result["stopped"] == "requests" and log.requests == 7
    assert log.committed_micro == 0  # a refused call is not billed


async def test_missing_usage_is_unknown_and_keeps_its_hold(tmp_path):
    await simulate(tmp_path / "r.jsonl", TASKS.tasks[:4], backend=Simulated(TASKS.tasks, no_usage=1.0))
    log = runs.read(tmp_path / "r.jsonl")
    cells = list(log.cells.values())
    assert len(cells) == 12 and all(c["cost_micro"] is None and c["outcome"] == "ok" for c in cells)
    assert log.committed_micro == sum(c["held_micro"] for c in cells) > 0
    r = await report.build(log, TASKS, repeats=2, everything_in_test=True)
    assert r["policies"]["strongest"]["usd_per_correct"] is None and r["policies"]["strongest"]["unknown_cost"] == 4


@pytest.mark.parametrize("fault,outcome", [({"malformed": 1.0}, "bad_reply"), ({"broken": 1.0}, "http_500")])
async def test_an_unclear_failure_is_not_sent_again(tmp_path, fault, outcome):
    await simulate(tmp_path / "r.jsonl", TASKS.tasks[:3], backend=Simulated(TASKS.tasks, **fault), retries=3)
    log = runs.read(tmp_path / "r.jsonl")
    assert log.requests == 9 and {c["outcome"] for c in log.cells.values()} == {outcome}
    assert all(c["cost_micro"] is None for c in log.cells.values())  # it may have been billed


async def test_a_price_that_was_too_low_stops_the_run(tmp_path):
    class Wordy(Simulated):
        async def call(self, target, request):
            chunk, ms = await super().call(target, request)
            chunk.tokens_out = 1_000_000
            return chunk, ms
    result = await simulate(tmp_path / "r.jsonl", backend=Wordy(TASKS.tasks), concurrency=1)
    assert result["stopped"] == "cost above the hold" and runs.read(tmp_path / "r.jsonl").requests == 1


# ---- stopping and going on
async def test_resume_asks_only_what_is_missing(tmp_path):
    path = tmp_path / "r.jsonl"
    await simulate(path, max_requests=50)
    first = runs.read(path)
    seen = []

    class Watching(Simulated):
        async def call(self, target, request):
            seen.append((request["task"], target.id))
            return await super().call(target, request)
    result = await simulate(path, backend=Watching(TASKS.tasks))
    log = runs.read(path)
    assert result["stopped"] is None and len(log.cells) == len(TASKS.tasks) * 3
    assert not set(seen) & set(first.cells) and len(seen) == len(set(seen)) == log.requests - 50


async def test_a_crash_after_sending_is_never_repeated(tmp_path):
    path = tmp_path / "r.jsonl"
    await simulate(path, TASKS.tasks[:2])
    lines = path.read_text().splitlines()
    last = json.loads(lines[-1])
    path.write_text("\n".join(lines[:-1]) + "\n" + lines[-1][:20])  # the machine stopped while writing the result
    result = await simulate(path, TASKS.tasks[:2])
    cell = runs.read(path).cells[last["task"], last["target"]]
    assert result["sent"] == 0 and cell["outcome"] == "lost" and cell["cost_micro"] is None


async def test_cancelling_keeps_the_money_on_hold(tmp_path):
    class Slow(Simulated):
        async def call(self, target, request):
            await asyncio.sleep(30)
    job = asyncio.create_task(simulate(tmp_path / "r.jsonl", backend=Slow(TASKS.tasks), concurrency=4))
    await asyncio.sleep(0.2)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    log = runs.read(tmp_path / "r.jsonl")
    assert [c["outcome"] for c in log.cells.values()] == ["cancelled"] * 4 and log.committed_micro > 0


async def test_a_run_is_not_continued_with_other_settings_or_twice_at_once(tmp_path):
    path = tmp_path / "r.jsonl"
    log = runs.Log.open(path, header())
    with pytest.raises(runs.Mismatch, match="already"):
        runs.Log.open(path, header())
    log.close()
    dearer = [Target(t.provider, t.model, t.input_per_m * 2, t.output_per_m) for t in MODELS]
    with pytest.raises(runs.Mismatch, match="models"):
        runs.Log.open(path, header(models=dearer))
    with pytest.raises(runs.Mismatch, match="source"):
        runs.Log.open(path, header(source="live"))


async def test_a_result_that_was_written_twice_is_refused(tmp_path):
    path = tmp_path / "r.jsonl"
    await simulate(path, TASKS.tasks[:1])
    path.write_text(path.read_text() + path.read_text().splitlines()[-1] + "\n")
    with pytest.raises(runs.Mismatch, match="twice"):
        runs.read(path)


# ---- comparing
async def test_policies_see_the_same_tasks_and_strongest_is_the_strongest(tmp_path):
    await simulate(tmp_path / "r.jsonl")
    r = await report.build(runs.read(tmp_path / "r.jsonl"), TASKS, repeats=20)
    p = r["policies"]
    assert set(p) == {"strongest", "cheapest", "rules", "learned"} and len({x["tasks"] for x in p.values()}) == 1
    assert p["strongest"]["models"] == {MODELS[0].id: 1.0} and p["cheapest"]["models"] == {MODELS[2].id: 1.0}
    assert p["cheapest"]["usd_per_1000"] < p["rules"]["usd_per_1000"] < p["strongest"]["usd_per_1000"]
    low, high = p["rules"]["quality_range"]
    assert low <= p["rules"]["quality"] <= high and r["source"] == "simulation"
    assert "not evidence" in report.text(r)


async def test_a_failed_first_model_falls_back_and_both_are_paid(tmp_path):
    down = Simulated(TASKS.tasks, broken={MODELS[0].id: 1.0})
    await simulate(tmp_path / "r.jsonl", backend=down)
    p = (await report.build(runs.read(tmp_path / "r.jsonl"), TASKS, repeats=2))["policies"]["strongest"]
    assert p["completed"] == 1.0 and p["first_try"] == 0 and p["unknown_cost"] == p["tasks"]


def test_a_perfect_score_on_few_tasks_is_not_certain():
    import numpy as np
    low, high = report._quality_range(np.ones(24), [f"f{i // 3}" for i in range(24)], None)
    assert high == 1 and .6 < low < .7  # eight families


async def test_answers_for_a_person_are_blind_and_count_after_the_review(tmp_path):
    await simulate(tmp_path / "r.jsonl")
    log = runs.read(tmp_path / "r.jsonl")
    rows = report.to_review(log, TASKS)
    assert rows and not any(m.model in json.dumps(rows) for m in MODELS)
    before = await report.build(log, TASKS, repeats=2)
    after = await report.build(log, TASKS, repeats=2, reviews=[{**r, "good": True} for r in rows])
    assert before["split"]["waiting_for_review"] > 0 == after["split"]["waiting_for_review"]


def test_rules_never_look_at_the_label():
    t = next(t for t in TASKS.tasks if t.category == "maths")
    other = dataset.Task(t.id, t.family, "support", "hard", t.input, t.reference, t.grading)
    assert policies.rules(t, MODELS) == policies.rules(other, MODELS)


async def test_the_published_simulation_can_be_repeated(tmp_path):
    from evals.__main__ import simulation
    assert await simulation(tmp_path / "r.jsonl") == json.loads(runs.BASELINE.read_text())


# ---- live mode, against a provider on this machine
@pytest.fixture
async def provider():
    asked = []

    async def answer(request):
        body = await request.json()
        asked.append((request.headers.get("authorization"), body))
        return web.json_response({"choices": [{"message": {"content": "42"}, "finish_reason": "stop"}],
                                  "usage": {"prompt_tokens": 20, "completion_tokens": 2}})
    app = web.Application()
    app.router.add_post("/v1/chat/completions", answer)
    runner = web.AppRunner(app)
    await runner.setup()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    await web.TCPSite(runner, "127.0.0.1", port).start()
    yield f"http://127.0.0.1:{port}/v1", asked
    await runner.cleanup()


def models_file(tmp_path, url, **change):
    today = live.today().isoformat()
    model = {"name": "local", "type": "openai", "base_url": url, "api_key_env": "EVAL_TEST_KEY", "model": "m1",
             "input_per_m": 1.0, "output_per_m": 2.0, "price_source": "https://example.com/prices", "price_checked": today, **change}
    path = tmp_path / "models.yaml"
    path.write_text(json.dumps({"models": [model]}))  # JSON is also YAML
    return path


@pytest.mark.parametrize("change,words", [
    ({"price_checked": None}, "price_checked"), ({"price_checked": "2020-01-01"}, "older than"),
    ({"input_per_m": None}, "input_per_m"), ({"output_per_m": float("nan")}, "output_per_m"), ({"output_per_m": 0}, "free"),
    ({"price_source": ""}, "price_source"), ({"base_url": "http://example.com/v1"}, "https")])
def test_live_mode_wants_prices_that_can_be_checked(tmp_path, monkeypatch, change, words):
    monkeypatch.setenv("EVAL_TEST_KEY", "k")
    with pytest.raises(Refused, match=words):
        load_models(models_file(tmp_path, "https://example.com/v1", **change), ["local/m1"])


def test_live_mode_wants_a_key_and_an_allowed_model(tmp_path, monkeypatch):
    path = models_file(tmp_path, "https://example.com/v1")
    with pytest.raises(Refused, match="EVAL_TEST_KEY"):
        load_models(path, ["local/m1"])
    monkeypatch.setenv("EVAL_TEST_KEY", "k")
    with pytest.raises(Refused, match="allow"):
        load_models(path, [])
    with pytest.raises(Refused, match="local/m2"):
        load_models(path, ["local/m2"])


def test_live_mode_only_shows_a_plan_unless_told_to_send(tmp_path, monkeypatch, capsys):
    from evals.__main__ import main
    monkeypatch.setenv("EVAL_TEST_KEY", "very-secret")
    path = models_file(tmp_path, "https://example.com/v1")
    args = ["live", "--models", str(path), "--allow", "local/m1", "--out", str(tmp_path / "r.jsonl")]
    with pytest.raises(SystemExit):
        main(args)  # no budget
    for bad in ("0", "nan", "-1", "inf"):
        with pytest.raises(SystemExit):
            main([*args, "--max-usd", bad, "--max-requests", "5"])
    assert main([*args, "--max-usd", "0.5", "--max-requests", "5"]) == 0
    assert "Nothing was sent" in capsys.readouterr().out and not (tmp_path / "r.jsonl").exists()


async def test_live_mode_sends_records_and_keeps_the_key_out_of_the_file(tmp_path, monkeypatch, provider):
    url, asked = provider
    monkeypatch.setenv("EVAL_TEST_KEY", "very-secret")
    models = load_models(models_file(tmp_path, url), ["local/m1"])
    out = tmp_path / "r.jsonl"
    result = await live.run(out, TASKS, TASKS.tasks[:6], models, seed=7, max_usd=0.5, max_requests=4, concurrency=2, timeout_s=5)
    log = runs.read(out)
    assert result["stopped"] == "requests" and len(asked) == 4 and asked[0][0] == "Bearer very-secret"
    assert log.header["source"] == "live" and all(c["cost_micro"] == 24 for c in log.cells.values())
    assert "very-secret" not in out.read_text()


def test_the_worst_case_is_never_below_a_real_count():
    rng = random.Random(1)
    t = Target(Provider("p", "openai", "http://x"), "m", 1.0, 2.0)
    for _ in range(50):
        text = "".join(rng.choice("aé漢😀 \n") for _ in range(rng.randint(1, 400)))
        task = dataset.Task("x", "f", "maths", "easy", text, "1", {"method": "number"}, 30)
        assert plan([task], [t]) >= t.cost(len(text), 30)


async def test_room_for_thinking_is_asked_for_and_held(tmp_path, provider, monkeypatch):
    from evals.collect import request_for, worst_case
    task, model = TASKS.tasks[0], MODELS[0]
    assert request_for(task, 1000)["max_tokens"] == task.max_tokens + 1000
    assert worst_case(task, model, 1000) == pytest.approx(worst_case(task, model) + 1000 * model.output_per_m, abs=1)
    head = {**runs.header(TASKS, TASKS.tasks, MODELS, "live", 7), "thinking": 1000}
    runs.Log.open(tmp_path / "r.jsonl", head).close()
    with pytest.raises(runs.Mismatch, match="thinking"):  # answers with and without room are not comparable
        runs.Log.open(tmp_path / "r.jsonl", {**head, "thinking": 0})
