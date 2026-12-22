"""Tables for workspaces. Postgres when DATABASE_URL is set, otherwise a local SQLite file."""
import asyncio
import os
import random
import time
import uuid

from sqlalchemy import JSON, BigInteger, Boolean, Column, Float, ForeignKey, Index, Integer, MetaData, String, Table, Text, event, text
from sqlalchemy import inspect as look_at
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import CreateSchema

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
    Column("email", String(200), unique=True),
    Column("password", String(200)),
    Column("keep_text", Boolean, nullable=False, default=False),
    Column("seen_at", BigInteger, nullable=False, default=now))

sessions = table(
    "sessions", workspace_column(),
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
    Index("one_route_name", "workspace_id", "name", unique=True))

keys = table(
    "keys", workspace_column(),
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
    Index("latest_requests", "workspace_id", "at_ms"))

events = table(
    "events", workspace_column(),
    Column("kind", String(30), nullable=False),
    Column("text", String(300), nullable=False))


def make_engine():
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
    return create_async_engine(url, pool_size=5, pool_pre_ping=True, connect_args={
        "ssl": False if ssl == "disable" else ssl, "statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__{uuid.uuid4()}__"},
    ).execution_options(schema_translate_map={None: SCHEMA})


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


async def create_tables(engine):
    """Several gateways may start together, so only one at a time looks for missing tables."""
    if engine.dialect.name == "postgresql":
        async with engine.begin() as c:
            await c.execute(text("SELECT pg_advisory_xact_lock(hashtext('llm_gateway tables'))"))
            await c.execute(CreateSchema(SCHEMA, if_not_exists=True))
            await c.run_sync(prepare)
        return
    for attempt in range(20):
        try:
            async with engine.connect() as c:
                await c.exec_driver_sql("PRAGMA journal_mode=WAL")  # stays on for this file
            async with engine.begin() as c:
                await c.run_sync(prepare)
            return
        except OperationalError:  # another gateway is creating the same tables right now
            if attempt == 19:
                raise
            await asyncio.sleep(0.1 + random.random() / 5)
