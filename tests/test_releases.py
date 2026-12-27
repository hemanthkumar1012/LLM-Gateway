import asyncio
import random
import sqlite3

from sqlalchemy import create_engine

from gateway.releases import compare, true_range
from tests.test_workspaces import open_console, saved  # noqa: F401
from workspaces import db


def arm(n, failed=0, slow=0, votes=0, poor=0):
    return {"n": n, "failed": failed, "slow": slow, "votes": votes, "poor": poor}


def test_verdicts():
    assert compare({"old": arm(0), "new": arm(0)})[0] == "running"
    assert compare({"old": arm(20), "new": arm(6, failed=6)})[0] == "worse"
    assert compare({"old": arm(300, failed=3), "new": arm(20, failed=1)})[0] == "running"  # one failure is not proof
    assert compare({"old": arm(300), "new": arm(150)})[0] == "ready"
    assert compare({"old": arm(300, votes=80, poor=4), "new": arm(150, votes=40, poor=25)})[0] == "worse"


def test_looking_all_the_time_does_not_create_false_alarms():
    """The promise is at most 5% over the whole life of a release. 300 releases, 1000 looks each."""
    rng, alarms = random.Random(7), 0
    for _ in range(300):
        bad = [0, 0]
        for n in range(1, 1001):
            bad = [b + (rng.random() < 0.1) for b in bad]
            if n % 5 == 0 and true_range(bad[1], n)[0] > true_range(bad[0], n)[1]:
                alarms += 1
                break
    assert alarms <= 15


async def test_a_bad_line_is_taken_off_and_nobody_notices(open_console):
    me = await open_console()
    route = (await me("GET", "/routes"))[0]
    gamma = route["targets"].pop()
    await me("PUT", f"/routes/{route['id']}", {k: route[k] for k in ("name", "targets")} | {"hedge": False})
    await me("POST", f"/routes/{route['id']}/release", {"target": gamma, "share": 0.5})
    await me("PUT", "/lab/gamma", {"mode": "error"})
    key, seen = await me.key(), []
    for _ in range(80):
        r = await me.chat(key)
        assert r.status_code == 200  # the old line answers every time
        seen.append(r.headers.get("x-gateway-release"))
        if seen[-1] is None:
            break
    assert "new" in seen and seen[-1] is None and len(seen) < 80
    for _ in range(30):
        trial = await me("GET", f"/routes/{route['id']}/release")
        if trial["state"] != "running":
            break
        await asyncio.sleep(0.1)
    assert trial["state"] == "rolled_back" and "failed" in trial["why"]
    assert any("taken off" in e["text"] for e in await me("GET", "/events"))
    assert len((await me("GET", "/routes"))[0]["targets"]) == 2


async def test_a_good_line_is_promoted_and_users_keep_their_line(open_console):
    me = await open_console()
    route = (await me("GET", "/routes"))[0]
    beta = route["targets"][1]
    start = {"target": beta, "share": 0.5}
    await me("POST", f"/routes/{route['id']}/release", start)
    await me("POST", f"/routes/{route['id']}/release", start, expect=409)
    key = await me.key(rpm=600)
    arms = {(await me.chat(key, user="ravi")).headers["x-gateway-release"] for _ in range(6)}
    assert len(arms) == 1
    rs = await asyncio.gather(*(me.chat(key) for _ in range(20)))
    new = next(r for r in rs if r.headers["x-gateway-release"] == "new")
    assert new.json()["model"] == "Gemini 3.5 Flash-Lite/simulated"
    vote = {"headers": {"authorization": f"Bearer {key}"}, "json": {"id": new.json()["id"], "good": False}}
    assert (await me.c.post("/v1/feedback", **vote)).status_code == 200
    assert (await me.c.post("/v1/feedback", **vote)).status_code == 404  # one vote for each answer
    trial = await me("GET", f"/routes/{route['id']}/release")
    assert sum(trial["checks"][0][a]["total"] for a in ("old", "new")) >= 20 and trial["checks"][2]["new"]["bad"] == 1
    done = await me("POST", f"/routes/{route['id']}/release/end", {"promote": True})
    assert done["targets"][0] == beta and len(done["targets"]) == 3 and done["release"]["state"] == "promoted"
    other = await open_console()
    await other("GET", f"/routes/{route['id']}/release", expect=404)
    await other("POST", f"/routes/{route['id']}/release", start, expect=404)


async def test_tools_in_the_playground_and_key(open_console):
    me = await open_console()
    tool = {"type": "function", "function": {"name": "get_order", "parameters": {"type": "object", "properties": {"id": {"type": "string"}}}}}
    r = await me("POST", "/playground", {"model": "main", "messages": [{"role": "user", "content": "order 1042"}], "tools": [tool]})
    assert r["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "get_order"
    assert (await saved(me, 1))[0]["status"] == "ok"


def test_an_older_database_gets_the_new_column(tmp_path):
    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as c:
        db.meta.create_all(c)
        c.exec_driver_sql("ALTER TABLE routes DROP COLUMN release")
    with engine.begin() as c:
        db.prepare(c)
        db.prepare(c)  # and a second start changes nothing
    columns = [r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(routes)")]
    assert columns.count("release") == 1
