"""Turns database rows into what the gateway needs, and writes down what happened."""
import asyncio
import calendar
import logging
import time
from dataclasses import dataclass, field, replace

from redis.exceptions import RedisError
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from gateway.config import Provider, Space, Target, Team
from gateway.releases import Release, reason

from . import alerts, catalog, company, db, engineer, notify, replay
from .engineer import Engineer
from .secrets import Safe, fingerprint

log = logging.getLogger("gateway")
STALE_S = 3600              # how long the last known state may be used while the database is away
KEEP_S = 300                 # settings are read again after this time, changed or not
CHECK_S = 1                  # how often the version is compared, so a change is noticed within this time
NO_REDIS_S = 10              # without Redis nobody can say that something changed, so do not trust it for long
KEEP_REQUESTS_S = 30 * 86400
KEEP_GUESTS_S = 7 * 86400    # a workspace without an account is removed after a quiet week


@dataclass
class Known:
    """Something read from the database, and the version of the settings that it belongs to."""
    value: object
    workspace_id: str
    version: str
    until: float       # when it has to be read again
    checked: float = 0  # not yet: something may have changed while it was being read
    read: float = field(default_factory=time.monotonic)


class Service:
    def __init__(self, store, client, http, ask, refused):
        self.reader, self.safe, self.store = db.make_engine(), Safe(), store
        self.engine = db.for_writing(self.reader)
        # ask(team, request) sends a request through the gateway itself, with all its protections.
        # It raises Refused when the gateway says no.
        self.client, self.http, self.ask, self.Refused, self.releases = client, http, ask, refused, None
        self.engineer = Engineer(self)
        self.temporary = self.engine.dialect.name == "sqlite"
        self.teams, self.spaces = {}, {}
        self.queue = asyncio.Queue(maxsize=10000)
        self.jobs, self.small_jobs = [], set()

    async def start(self):
        await db.create_tables(self.engine)
        self.jobs = [asyncio.create_task(self._write_requests()), asyncio.create_task(self._clean_up()),
                     asyncio.create_task(alerts.watch(self, self.client))]

    async def stop(self):
        for job in (*self.jobs[1:], *self.small_jobs, *replay.running, *engineer.working):
            job.cancel()
        await self.queue.put(None)
        await asyncio.wait([self.jobs[0]], timeout=5)
        await self.engine.dispose()

    # ---- database helpers
    async def rows(self, query):
        async with self.reader.connect() as c:
            return [dict(r) for r in (await c.execute(query)).mappings()]

    async def one(self, query):
        return next(iter(await self.rows(query)), None)

    async def write(self, *queries):
        async with self.engine.begin() as c:
            return [(await c.execute(q)).rowcount for q in queries]

    def later(self, work):
        """Runs something that nobody has to wait for."""
        async def run():
            try:
                await work
            except Exception:
                log.warning("a background job failed", exc_info=True)
        job = asyncio.create_task(run())
        self.small_jobs.add(job)
        job.add_done_callback(self.small_jobs.discard)

    # ---- configuration
    async def still_true(self, known):
        now = time.monotonic()
        if now >= known.until:
            return False
        if now < known.checked + CHECK_S:
            return True
        try:
            same = await self.store.settings_version(known.workspace_id) == known.version
        except RedisError:
            return now < known.read + NO_REDIS_S
        if same:
            known.checked = now
        return same

    async def version(self, workspace_id):
        """Ask for it BEFORE reading the settings. A change in between then makes them look old, never new."""
        try:
            return await self.store.settings_version(workspace_id)
        except RedisError:
            return ""

    async def space(self, workspace_id):
        cached = self.spaces.get(workspace_id)
        if cached and await self.still_true(cached):
            return cached.value
        version = await self.version(workspace_id)
        workspace, ready, rows = await asyncio.gather(
            self.one(select(db.workspaces).where(db.workspaces.c.id == workspace_id)),
            self.ready_providers(workspace_id),
            self.rows(select(db.routes).where(db.routes.c.workspace_id == workspace_id)))
        if not workspace:
            return None  # deleted a moment ago

        def line(t):
            return Target(ready[t["provider_id"]], t["model"], t["input_per_m"], t["output_per_m"], workspace_id)

        chains, releases = {}, {}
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
        self.spaces[workspace_id] = Known(space, workspace_id, version, time.monotonic() + KEEP_S)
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
        await self.forget(workspace_id)
        return dict(route)

    async def release_verdict(self, release, state, checks):
        """Called by one gateway copy, once, when the numbers have become clear."""
        workspace_id, name = release.target.scope, release.target.id
        if state == "ready":
            await self.add_event(workspace_id, "release", f"{name} is as good as the old line and can go first")
        elif route := await self.end_release(workspace_id, release.route_id, release.id, "rolled_back", checks, reason(checks)):
            await self.add_event(workspace_id, "line_closed", f"{name} was taken off {route['name']}: {reason(checks)}")

    async def forget(self, workspace_id):
        """Call this after every change of the settings, once it is saved. It reaches all gateway copies."""
        self.spaces.pop(workspace_id, None)
        self.teams = {k: v for k, v in self.teams.items() if v.workspace_id != workspace_id}
        try:
            await self.store.settings_changed(workspace_id)
        except RedisError:
            self.later(self._tell_the_others(workspace_id))

    async def _tell_the_others(self, workspace_id):
        end = time.monotonic() + KEEP_S  # after that nobody has the old settings any more
        while time.monotonic() < end:
            await asyncio.sleep(1)
            try:
                return await self.store.settings_changed(workspace_id)
            except RedisError:
                pass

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
        return await self._team((db.keys.c.workspace_id == workspace_id) & db.keys.c.internal, f"playground {workspace_id}", workspace_id)

    async def _team(self, condition, cache_key, workspace_id=None):
        cached = self.teams.get(cache_key)
        if cached and await self.still_true(cached):
            return cached.value
        try:
            known = await self._load_team(condition, workspace_id)
        except (SQLAlchemyError, OSError) as e:
            # Without the database nobody can change a key or a route, so the last known state is still
            # the best one. It is used for an hour at most, because a revoked key must not live for ever.
            if not cached or time.monotonic() > cached.until + STALE_S:
                raise self.Refused(503, "not_ready", "The service cannot check keys right now. Try again in a moment.") from e
            log.warning("the database is away, using the last known state of %s", cached.value.name)
            return cached.value
        self.teams.pop(cache_key, None)
        if not known:
            return None
        if len(self.teams) > 5000:
            self.teams.clear()
        self.teams[cache_key] = known
        return known.value

    async def _load_team(self, condition, workspace_id=None):
        key = select(db.keys).where(condition)
        if not workspace_id:
            row = await self.one(key)
            if not row:
                return None
            workspace_id = row["workspace_id"]
        # The key is read again after its version is known. It may have been revoked a moment ago.
        version = await self.version(workspace_id)
        row, space = await asyncio.gather(self.one(key), self.space(workspace_id))
        if not row or row["revoked_at"] or (row["expires_at"] and row["expires_at"] < db.now()):
            return None
        if space_paused := await self.one(select(db.workspaces.c.paused_at).where(db.workspaces.c.id == workspace_id)):
            if space_paused["paused_at"]:
                raise self.Refused(403, "paused", "This company is paused. Ask its owner.")
        if row["person_id"]:
            person = await self.one(company.person_of_key(row))
            if not person:
                return None
            if person["paused"]:
                raise self.Refused(403, "paused", "Your access is paused. Ask the owner of your company.")
        team = Team(name=f"key {row['id']}", rpm=row["rpm"], tpm=row["rpm"] * 20000,
                    monthly_budget_usd=row["budget_usd"], mask_personal_data=row["mask"], batch=row["batch"],
                    space=space, key_id=row["id"])
        await self._restore_budget(team)
        self.later(self.write(update(db.keys).where(db.keys.c.id == row["id"]).values(used_at=db.now()),
                         update(db.workspaces).where(db.workspaces.c.id == row["workspace_id"]).values(seen_at=db.now())))
        lasts = min(KEEP_S, row["expires_at"] - db.now()) if row["expires_at"] else KEEP_S
        return Known(team, workspace_id, version, time.monotonic() + lasts)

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

    async def signed_in(self, person_id):
        await notify.signed_in(self, person_id)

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
