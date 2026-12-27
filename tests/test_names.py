"""Workspaces from before the simulated providers were named after the models they stand for."""
import os

import pytest
from sqlalchemy import select

from workspaces import db


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.getenv("TEST_DATABASE_URL", ""))
    monkeypatch.setenv("SQLITE_PATH", f"{tmp_path}/old.db")
    engine = db.make_engine()
    await db.create_tables(engine)
    yield engine
    await engine.dispose()


async def test_an_old_workspace_keeps_its_lines_and_its_log(engine):
    async with engine.begin() as c:
        await c.execute(db.workspaces.insert().values(id="old", name="Old one"))
        for id_, name, kind in (("p1", "Alpha", "alpha"), ("p2", "Beta", "beta"), ("p3", "Alpha", "gemini"), ("p4", "My own", "gamma")):
            await c.execute(db.providers.insert().values(id=id_, workspace_id="old", name=name, kind=kind))
        lines = [{"provider_id": "p1", "model": "fast", "input_per_m": 1.5, "output_per_m": 7.5}, {"provider_id": "p3", "model": "fast"}]
        await c.execute(db.routes.insert().values(id="r1", workspace_id="old", name="main", targets=lines,
                                                  release={"id": "x", "state": "running", "target": {"provider_id": "p2", "model": "cheap"}}))
        await c.execute(db.requests.insert().values(
            id="q1", workspace_id="old", at_ms=1, status="ok", target="Beta/cheap", ms=5, cost=0, saved=0, tokens_in=1, tokens_out=1,
            rescued=True, streamed=False, masked={}, question='He said "Alpha/fast"',
            attempts=[{"target": "Alpha/fast", "outcome": "http_503"}, {"target": "Beta/cheap", "outcome": "ok"}]))
    for _ in range(2):  # every start runs it again
        await db.create_tables(engine)
    async with engine.connect() as c:
        names = {p.id: p.name for p in await c.execute(select(db.providers).where(db.providers.c.workspace_id == "old"))}
        route = (await c.execute(select(db.routes).where(db.routes.c.id == "r1"))).one()
        row = (await c.execute(select(db.requests).where(db.requests.c.id == "q1"))).one()
    assert names == {"p1": "Gemini 3.8 Flash", "p2": "Gemini 3.5 Flash-Lite", "p3": "Alpha", "p4": "My own"}
    assert [t["model"] for t in route.targets] == ["simulated", "fast"] and route.targets[0]["input_per_m"] == 1.5
    assert route.release["target"]["model"] == "simulated"
    assert row.target == "Gemini 3.5 Flash-Lite/simulated" and row.question == 'He said "Alpha/fast"'
    assert [a["target"] for a in row.attempts] == ["Gemini 3.8 Flash/simulated", "Gemini 3.5 Flash-Lite/simulated"]
    async with engine.begin() as c:
        await c.execute(db.workspaces.delete().where(db.workspaces.c.id == "old"))
