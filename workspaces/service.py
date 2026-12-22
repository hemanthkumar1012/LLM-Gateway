"""Turns database rows into what the gateway needs, and writes down what happened."""
import asyncio
import calendar
import logging
import time
from dataclasses import replace

from redis.exceptions import RedisError
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from gateway.config import Provider, Space, Target, Team
from gateway.releases import Release, reason

from . import alerts, catalog, db, engineer, replay
from .engineer import Engineer
from .secrets import Safe, fingerprint

log = logging.getLogger("gateway")
STALE_S = 3600              # how long the last known state may be used while the database is away
CONFIG_TTL_S = 10            # other gateway copies notice a change within this time
KEEP_REQUESTS_S = 30 * 86400
KEEP_GUESTS_S = 7 * 86400    # a workspace without an account is removed after a quiet week


class Service:
    def __init__(self, store, client, http, ask, refused):
        self.engine, self.safe, self.store = db.make_engine(), Safe(), store
        # ask(team, request) sends a request through the gateway itself, with all its protections.
        # It raises Refused when the gateway says no.
        self.client, self.http, self.ask, self.Refused, self.releases = client, http, ask, refused, None
        self.engineer = Engineer(self)
        self.temporary = self.engine.dialect.name == "sqlite"
        self.teams, self.spaces = {}, {}
        self.queue = asyncio.Queue(maxsize=10000)
        self.jobs = []

    async def start(self):
        await db.create_tables(self.engine)
        self.jobs = [asyncio.create_task(self._write_requests()), asyncio.create_task(self._clean_up()),
                     asyncio.create_task(alerts.watch(self, self.client))]

    async def stop(self):
        for job in (*self.jobs[1:], *replay.running, *engineer.working):
            job.cancel()
        await self.queue.put(None)
        await asyncio.wait([self.jobs[0]], timeout=5)
        await self.engine.dispose()

    # ---- database helpers
    async def rows(self, query):
        async with self.engine.connect() as c:
            return [dict(r) for r in (await c.execute(query)).mappings()]

    async def one(self, query):
        return next(iter(await self.rows(query)), None)

    async def write(self, *queries):
        async with self.engine.begin() as c:
            return [(await c.execute(q)).rowcount for q in queries]

    # ---- configuration
    async def space(self, workspace_id):
        cached = self.spaces.get(workspace_id)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        workspace = await self.one(select(db.workspaces).where(db.workspaces.c.id == workspace_id))
        ready = await self.ready_providers(workspace_id)

        def line(t):
            return Target(ready[t["provider_id"]], t["model"], t["input_per_m"], t["output_per_m"], workspace_id)

        chains, releases, rows = {}, {}, await self.rows(select(db.routes).where(db.routes.c.workspace_id == workspace_id))
        for r in rows:
            chain = [line(t) for t in r["targets"] if t["provider_id"] in ready]
            if chain:
                chains[r["name"]] = chain
                x = r["release"]
                if x and x["state"] == "running" and x["target"]["provider_id"] in ready:
                    releases[r["name"]] = Release(x["id"], r["id"], line(x["target"]), x["share"], x["slow_ms"])

        def named(option):
            return frozenset(r["name"] for r in rows if r[option])
        space = Space(workspace_id, chains, named("hedge"), named("cache"), named("learn"), workspace["keep_text"], releases)
        self.spaces[workspace_id] = (time.monotonic() + CONFIG_TTL_S, space)
        return space

    async def ready_providers(self, workspace_id):
        """The providers whose keys can be read, by id."""
        ready = {}
        for p in await self.rows(select(db.providers).where(db.providers.c.workspace_id == workspace_id)):
            if p["kind"] in catalog.SIMULATED:
                ready[p["id"]] = Provider(p["name"], "openai", catalog.simulator_url(workspace_id, p["kind"]))
            elif key := self.safe.open(p["sealed_key"], workspace_id):
                kind = catalog.KINDS[p["kind"]]
                ready[p["id"]] = Provider(p["name"], kind["type"], kind["url"], key,
                                          kind.get("max_tokens_field", "max_tokens"))
        return ready

    # ---- releases
    async def end_release(self, workspace_id, route_id, release_id, state, checks, why=""):
        """Writes the result down once. Returns the route, or None if the release had already ended."""
        r = db.routes.c
        async with self.engine.begin() as c:
            route = (await c.execute(select(db.routes).where((r.id == route_id) & (r.workspace_id == workspace_id))
                                     .with_for_update())).mappings().first()
            release = route and route["release"]
            if not release or release["id"] != release_id or release["state"] != "running":
                return None
            values = {"release": {**release, "state": state, "ended_at": db.now(), "why": why, "checks": checks}}
            if state == "promoted":
                new = release["target"]
                rest = [t for t in route["targets"] if (t["provider_id"], t["model"]) != (new["provider_id"], new["model"])]
                values["targets"] = [new, *rest]
            await c.execute(update(db.routes).where(r.id == route_id).values(**values))
        self.forget(workspace_id)
        return dict(route)

    async def release_verdict(self, release, state, checks):
        """Called by one gateway copy, once, when the numbers have become clear."""
        workspace_id, name = release.target.scope, release.target.id
        if state == "ready":
            await self.add_event(workspace_id, "release", f"{name} is as good as the old line and can go first")
        elif route := await self.end_release(workspace_id, release.route_id, release.id, "rolled_back", checks, reason(checks)):
            await self.add_event(workspace_id, "line_closed", f"{name} was taken off {route['name']}: {reason(checks)}")

    def forget(self, workspace_id):
        self.spaces.pop(workspace_id, None)
        self.teams = {k: v for k, v in self.teams.items() if v[1].space.id != workspace_id}

    async def console_team(self, workspace_id, lines=None):
        """The console's own key. `lines` adds private routes, such as the model on test in a replay.
        Nothing here races, learns or answers from the cache: a comparison must not be mixed up."""
        team = await self.playground_team(workspace_id)
        ready = await self.ready_providers(workspace_id) if lines else {}
        extra = {name: [Target(ready[t["provider_id"]], t["model"], t["input_per_m"], t["output_per_m"], workspace_id) for t in chain]
                 for name, chain in (lines or {}).items()}
        none = frozenset()
        return replace(team, quiet=True, space=replace(team.space, routes={**team.space.routes, **extra}, hedge=none, cache=none, learn=none, releases={}))

    async def team_by_id(self, key_id):
        return await self._team(db.keys.c.id == key_id, f"id {key_id}")

    async def team_for_key(self, key):
        return await self._team(db.keys.c.key_hash == fingerprint(key), key)

    async def playground_team(self, workspace_id):
        return await self._team((db.keys.c.workspace_id == workspace_id) & db.keys.c.internal, f"playground {workspace_id}")

    async def _team(self, condition, cache_key):
        cached = self.teams.get(cache_key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        try:
            team = await self._load_team(condition)
        except (SQLAlchemyError, OSError) as e:
            # Without the database nobody can change a key or a route, so the last known state is still
            # the best one. It is used for an hour at most, because a revoked key must not live for ever.
            if not cached or time.monotonic() > cached[0] + STALE_S:
                raise self.Refused(503, "not_ready", "The service cannot check keys right now. Try again in a moment.") from e
            log.warning("the database is away, using the last known state of %s", cached[1].name)
            return cached[1]
        self.teams.pop(cache_key, None)
        if team:
            if len(self.teams) > 5000:
                self.teams.clear()
            self.teams[cache_key] = (time.monotonic() + CONFIG_TTL_S, team)
        return team

    async def _load_team(self, condition):
        row = await self.one(select(db.keys).where(condition))
        if not row or row["revoked_at"] or (row["expires_at"] and row["expires_at"] < db.now()):
            return None
        team = Team(name=f"key {row['id']}", rpm=row["rpm"], tpm=row["rpm"] * 20000,
                    monthly_budget_usd=row["budget_usd"], mask_personal_data=row["mask"], batch=row["batch"],
                    space=await self.space(row["workspace_id"]), key_id=row["id"])
        await self._restore_budget(team)
        await self.write(update(db.keys).where(db.keys.c.id == row["id"]).values(used_at=db.now()),
                         update(db.workspaces).where(db.workspaces.c.id == row["workspace_id"]).values(seen_at=db.now()))
        return team

    def month_start_ms(self):
        return calendar.timegm(time.strptime(self.store.month(), "%Y-%m")) * 1000

    async def _restore_budget(self, team):
        """Redis counts the spending. If it was emptied, start from what the request log says."""
        try:
            if await self.store.has_spending(team):
                return
            start = self.month_start_ms()
            r = db.requests.c
            spent = await self.one(select(func.sum(r.cost).label("cost")).where(
                (r.key_id == team.key_id) & (r.workspace_id == team.space.id) & (r.at_ms >= start)))
            await self.store.set_spending(team, int(spent["cost"] or 0))
        except RedisError:
            log.warning("could not restore the budget of %s", team.name)

    # ---- history
    def record(self, team, **request):
        try:
            self.queue.put_nowait({"id": db.new_id(), "created_at": db.now(), "at_ms": int(time.time() * 1000),
                                   "workspace_id": team.space.id, "key_id": team.key_id, **request})
        except asyncio.QueueFull:
            log.error("request log is full, one entry was dropped")

    async def _write_requests(self):
        """Requests are saved in groups in the background, so a slow database never slows an answer."""
        running = True
        while running:
            batch = [await self.queue.get()]
            await asyncio.sleep(0.2)
            while not self.queue.empty() and len(batch) < 500:
                batch.append(self.queue.get_nowait())
            running = None not in batch
            batch = [r for r in batch if r]
            if not batch:
                continue
            for attempt in range(3):
                try:
                    async with self.engine.begin() as c:
                        # The workspace may have been deleted while its last requests were on the way.
                        alive = set((await c.execute(select(db.workspaces.c.id).where(
                            db.workspaces.c.id.in_({r["workspace_id"] for r in batch})))).scalars())
                        if kept := [r for r in batch if r["workspace_id"] in alive]:
                            await c.execute(insert(db.requests), kept)
                    break
                except Exception:
                    log.exception("could not save %s requests, try %s", len(batch), attempt + 1)
                    await asyncio.sleep(1)

    async def add_event(self, workspace_id, kind, text, who="Gateway"):
        await self.write(insert(db.events).values(workspace_id=workspace_id, kind=kind, text=text[:300], who=who))

    async def _clean_up(self):
        while True:
            try:
                w = db.workspaces.c
                await self.write(
                    delete(db.requests).where(db.requests.c.created_at < db.now() - KEEP_REQUESTS_S),
                    delete(db.sessions).where(db.sessions.c.expires_at < db.now()),
                    delete(db.workspaces).where(w.id.not_in(select(db.members.c.workspace_id)) & (w.seen_at < db.now() - KEEP_GUESTS_S)))
            except Exception:
                log.exception("clean-up failed")
            await asyncio.sleep(6 * 3600)
