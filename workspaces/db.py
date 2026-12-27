"""Tables for workspaces. Postgres when DATABASE_URL is set, otherwise a local SQLite file."""
import asyncio
import os
import random
import time
import uuid

from sqlalchemy import JSON, BigInteger, Boolean, Column, Float, ForeignKey, Index, Integer, LargeBinary, MetaData, String, Table, Text, cast, event, func, text
from sqlalchemy import inspect as look_at
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import CreateSchema

from .catalog import SIMULATED

SCHEMA = "llm_gateway"  # its own schema, so the database can be shared with another project
meta = MetaData()


def new_id():
    return uuid.uuid4().hex


def now():
    return int(time.time())


def table(name, *columns):
    return Table(name, meta, Column("id", String(32), primary_key=True, default=new_id),
                 Column("created_at", BigInteger, nullable=False, default=now), *columns)


def workspace_column():
    return Column("workspace_id", ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)


workspaces = table(
    "workspaces",
    Column("name", String(60), nullable=False),
    Column("email", String(200), unique=True),  # before version 6 an account belonged to one workspace
    Column("password", String(200)),
    Column("keep_text", Boolean, nullable=False, default=False),
    Column("plan", String(20)),  # see company.py; empty = free
    Column("wants_plan_at", BigInteger),
    Column("paused_at", BigInteger),  # by the host
    Column("recruiter", Boolean),  # opened with one click to look around, without an account
    Column("seen_at", BigInteger, nullable=False, default=now))

people = table(
    "people",
    Column("email", String(200), nullable=False, unique=True),
    Column("password", String(200), nullable=False),
    Column("paused_at", BigInteger),  # by the host
    Column("seen_at", BigInteger))  # last use of the console, to about ten minutes

profiles = table(  # what people say about themselves; nobody has to
    "profiles",
    Column("person_id", ForeignKey("people.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("details", JSON, nullable=False),  # see profile.py
    Column("photo", LargeBinary),
    Column("photo_at", BigInteger))  # part of the photo's address, so that a new photo is not taken from a cache

google_accounts = table(
    "google_accounts",
    Column("person_id", ForeignKey("people.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("subject", String(255), nullable=False, unique=True),  # Google's number for the account; it never changes
    Column("email", String(200)))  # as Google last confirmed it

second_factors = table(  # two-step sign-in, see second.py
    "second_factors",
    Column("person_id", ForeignKey("people.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("sealed_secret", Text, nullable=False),
    Column("last_step", BigInteger, nullable=False),  # a code works once
    Column("confirmed_at", BigInteger))

recovery_codes = table(  # for somebody who lost the phone
    "recovery_codes",
    Column("person_id", ForeignKey("people.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("code_hash", String(64), nullable=False),
    Column("used_at", BigInteger))

settings = table(  # of the whole site, see notify.py
    "settings",
    Column("name", String(40), nullable=False, unique=True),
    Column("value", JSON, nullable=False))

members = table(
    "members", workspace_column(),
    Column("person_id", ForeignKey("people.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("role", String(10), nullable=False),  # owner, editor, user or viewer
    Column("paused_at", BigInteger),
    Index("one_membership", "workspace_id", "person_id", unique=True))

invites = table(
    "invites", workspace_column(),
    Column("role", String(10), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("expires_at", BigInteger, nullable=False),
    Column("used_at", BigInteger))

sessions = table(
    "sessions", workspace_column(),
    Column("person_id", String(32)),  # empty for a guest
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("expires_at", BigInteger, nullable=False))

providers = table(
    "providers", workspace_column(),
    Column("name", String(40), nullable=False),
    Column("kind", String(20), nullable=False),
    Column("sealed_key", Text),
    Column("key_hint", String(12)))

routes = table(
    "routes", workspace_column(),
    Column("name", String(40), nullable=False),
    Column("targets", JSON, nullable=False),  # [{provider_id, model, input_per_m, output_per_m}]
    Column("hedge", Boolean, nullable=False, default=False),
    Column("cache", Boolean, nullable=False, default=False),
    Column("learn", Boolean, nullable=False, default=False),
    Column("release", JSON(none_as_null=True)),  # the latest trial of a new line, see api.py
    Column("objective", JSON(none_as_null=True)),  # {good_pct, within_ms, days}
    Index("one_route_name", "workspace_id", "name", unique=True))

keys = table(
    "keys", workspace_column(),
    Column("person_id", String(32)),  # a person's own key, see company.py; empty for the key of an app
    Column("name", String(40), nullable=False),
    Column("key_hash", String(64), nullable=False, unique=True),
    Column("hint", String(12), nullable=False),
    Column("rpm", Integer, nullable=False),
    Column("budget_usd", Float, nullable=False),
    Column("mask", Boolean, nullable=False, default=True),
    Column("batch", Boolean, nullable=False, default=False),
    Column("internal", Boolean, nullable=False, default=False),  # the playground's own key
    Column("expires_at", BigInteger),
    Column("revoked_at", BigInteger),
    Column("used_at", BigInteger))

requests = table(
    "requests", workspace_column(),
    Column("at_ms", BigInteger, nullable=False),
    Column("key_id", String(32)),
    Column("route", String(40)),
    Column("status", String(40), nullable=False),
    Column("target", String(160)),
    Column("ms", Integer, nullable=False),
    Column("cost", BigInteger, nullable=False),   # micro-dollars
    Column("saved", BigInteger, nullable=False),
    Column("tokens_in", Integer, nullable=False),
    Column("tokens_out", Integer, nullable=False),
    Column("rescued", Boolean, nullable=False),
    Column("streamed", Boolean, nullable=False),
    Column("attempts", JSON, nullable=False),
    Column("masked", JSON, nullable=False),
    Column("question", Text),
    Column("answer", Text),
    Column("body", JSON(none_as_null=True)),  # the whole request, for replays; only if the owner keeps texts
    Index("latest_requests", "workspace_id", "at_ms"))

events = table(
    "events", workspace_column(),
    Column("kind", String(30), nullable=False),
    Column("text", String(300), nullable=False),
    Column("who", String(200)))

alerts = table(
    "alerts", workspace_column(),
    Column("rule", String(20), nullable=False),   # line_closed, failing, slow, budget or burn
    Column("value", Float),
    Column("service", String(20), nullable=False),
    Column("sealed_url", Text, nullable=False),
    Column("sent_at", BigInteger),
    Column("problem", String(200)))

replays = table(
    "replays", workspace_column(),
    Column("route", String(40), nullable=False),
    Column("source", String(10), nullable=False),  # history or samples
    Column("target", JSON, nullable=False),
    Column("judge", String(40)),
    Column("total", Integer, nullable=False),
    Column("max_usd", Float, nullable=False),
    Column("state", String(12), nullable=False),   # running, done or stopped
    Column("why", String(200)),
    Column("results", JSON, nullable=False),
    Column("touched_at", BigInteger, nullable=False, default=now))

incidents = table(
    "incidents", workspace_column(),
    Column("title", String(200), nullable=False),
    Column("state", String(12), nullable=False),   # working, waiting, fixed, undone, dismissed or healthy
    Column("steps", JSON, nullable=False),
    Column("plan", JSON(none_as_null=True)),
    Column("undo", JSON(none_as_null=True)),
    Column("touched_at", BigInteger, nullable=False, default=now))


def make_engine():
    """One pool of connections. On Postgres it is set up for reading: a single SELECT needs no BEGIN and
    no ROLLBACK, and each of them is a trip to a database that may be in another city."""
    raw = os.getenv("DATABASE_URL", "")
    if not raw:
        engine = create_async_engine(f"sqlite+aiosqlite:///{os.getenv('SQLITE_PATH', 'workspaces.db')}")

        @event.listens_for(engine.sync_engine, "connect")
        def setup(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
        return engine
    url = make_url(raw).set(drivername="postgresql+asyncpg")
    ssl = url.query.get("sslmode", "prefer")
    url = url.difference_update_query(["sslmode", "channel_binding"])
    # Supabase and other poolers hand each transaction a different connection, so prepared
    # statements must not be reused by name.
    return create_async_engine(url, pool_size=5, pool_pre_ping=True, isolation_level="AUTOCOMMIT", connect_args={
        "ssl": False if ssl == "disable" else ssl, "statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__{uuid.uuid4()}__"},
    ).execution_options(schema_translate_map={None: SCHEMA})


def for_writing(engine):
    """The same pool, with real transactions."""
    return engine if engine.dialect.name == "sqlite" else engine.execution_options(isolation_level="READ COMMITTED")


def prepare(connection):
    """Creates missing tables, and adds columns that a newer version brought. New columns are always
    optional, so older gateway copies keep working during an update."""
    meta.create_all(connection)
    schema = SCHEMA if connection.dialect.name == "postgresql" else None
    quote = connection.dialect.identifier_preparer.quote
    for t in meta.sorted_tables:
        there = {c["name"] for c in look_at(connection).get_columns(t.name, schema=schema)}
        for c in t.columns:
            if c.name not in there:
                name = f"{schema}.{quote(t.name)}" if schema else quote(t.name)
                connection.execute(text(f"ALTER TABLE {name} ADD COLUMN {quote(c.name)} {c.type.compile(connection.dialect)}"))


def move_old_accounts(connection):
    """Version 6 separated people from workspaces."""
    w, schema = workspaces.c, {None: SCHEMA} if connection.dialect.name == "postgresql" else {}
    connection = connection.execution_options(schema_translate_map=schema)
    for old in connection.execute(workspaces.select().where(w.email.is_not(None))).mappings().all():
        person = new_id()
        connection.execute(people.insert().values(id=person, email=old["email"], password=old["password"]))
        connection.execute(members.insert().values(workspace_id=old["id"], person_id=person, role="owner"))
        connection.execute(sessions.update().where(sessions.c.workspace_id == old["id"]).values(person_id=person))
        connection.execute(workspaces.update().where(w.id == old["id"]).values(email=None, password=None))


OLD_NAMES = {"alpha": ("Alpha", "fast"), "beta": ("Beta", "cheap"), "gamma": ("Gamma", "local")}


def rename_simulated(connection):
    """Until version 11 the simulated providers were called Alpha, Beta and Gamma. Their lines, trials and log
    get the new names too, so that a workspace keeps its history."""
    postgres = connection.dialect.name == "postgresql"
    connection = connection.execution_options(schema_translate_map={None: SCHEMA} if postgres else {})
    old = [p for p in connection.execute(providers.select().where(providers.c.kind.in_(OLD_NAMES))).mappings()
           if p["name"] == OLD_NAMES[p["kind"]][0]]
    if not old:
        return
    models = {p["id"]: (OLD_NAMES[p["kind"]][1], SIMULATED[p["kind"]][1]) for p in old}

    def renamed(target):
        before, after = models.get(target["provider_id"], (None, None))
        return {**target, "model": after} if before and target["model"] == before else target

    owners = {p["workspace_id"] for p in old}
    for r in connection.execute(routes.select().where(routes.c.workspace_id.in_(owners))).mappings().all():
        values = {"targets": [renamed(t) for t in r["targets"]]}
        if r["release"]:
            values["release"] = {**r["release"], "target": renamed(r["release"]["target"])}
        connection.execute(routes.update().where(routes.c.id == r["id"]).values(**values))
    for r in connection.execute(replays.select().where(replays.c.workspace_id.in_(owners))).mappings().all():
        connection.execute(replays.update().where(replays.c.id == r["id"]).values(target=renamed(r["target"])))
    for p in old:
        before, after = ("/".join(names[:2]) for names in (OLD_NAMES[p["kind"]], SIMULATED[p["kind"]]))
        log = requests.c.workspace_id == p["workspace_id"]
        connection.execute(requests.update().where(log & (requests.c.target == before)).values(target=after))
        attempts = func.replace(cast(requests.c.attempts, Text), f'"{before}"', f'"{after}"')
        connection.execute(requests.update().where(log & cast(requests.c.attempts, Text).contains(f'"{before}"'))
                           .values(attempts=cast(attempts, JSON) if postgres else attempts))
        # Last, because the old name is the sign that this workspace still has to be done.
        connection.execute(providers.update().where(providers.c.id == p["id"]).values(name=SIMULATED[p["kind"]][0]))


async def create_tables(engine):
    """Several gateways may start together, so only one at a time looks for missing tables."""
    if engine.dialect.name == "postgresql":
        async with engine.begin() as c:
            await c.execute(text("SELECT pg_advisory_xact_lock(hashtext('llm_gateway tables'))"))
            await c.execute(CreateSchema(SCHEMA, if_not_exists=True))
            await c.run_sync(prepare)
            await c.run_sync(move_old_accounts)
            await c.run_sync(rename_simulated)
        return
    for attempt in range(20):
        try:
            async with engine.connect() as c:
                await c.exec_driver_sql("PRAGMA journal_mode=WAL")  # stays on for this file
            async with engine.begin() as c:
                await c.run_sync(prepare)
                await c.run_sync(move_old_accounts)
                await c.run_sync(rename_simulated)
            return
        except OperationalError:  # another gateway is creating the same tables right now
            if attempt == 19:
                raise
            await asyncio.sleep(0.1 + random.random() / 5)
