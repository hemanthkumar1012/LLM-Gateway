import asyncio


async def activity(api):
    await asyncio.sleep(0.1)
    r = await api.c.get(api.stack["gw"][1] + "/admin/activity", headers={"authorization": "Bearer admin"})
    return r.json()


async def test_counts_who_answered_and_what_was_saved(api):
    await api.ask()
    await api.sim("alpha", mode="error")
    await api.ask()
    await api.ask(stream=True)
    await api.sim("beta", mode="error")
    await api.ask()
    d = await activity(api)
    assert {k: d["totals"][k] for k in ("requests", "answered", "rescued", "failed")} == {
        "requests": 4, "answered": 3, "rescued": 2, "failed": 1}
    assert sum(b["answered"].get("beta/b", 0) for b in d["buckets"]) == 2
    assert {t["id"]: (t["answered"], t["failed"]) for t in d["targets"]} == {"alpha/a": (1, 3), "beta/b": (2, 1)}
    assert d["totals"]["saved_usd"] > 0 and len(d["buckets"]) == 30


async def test_prompts_are_never_stored(api, stack):
    await api.ask(messages=[{"role": "user", "content": "top secret words"}])
    await asyncio.sleep(0.1)
    assert "secret" not in str(stack["redis"].xrange("activity"))


async def test_team_limit_on_answer_length(api, stack):
    r = await api.ask(key="masked", max_tokens=5000)
    assert r.status_code == 200
    assert (await api.sim("alpha"))["last_max_tokens"] == 40
