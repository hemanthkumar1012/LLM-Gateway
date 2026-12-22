"""The console's API. A visitor gets a workspace with one click; an account only makes it permanent."""
import calendar
import os
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import and_, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from gateway.activity import summarise
from gateway.learner import KINDS, owner_scores
from gateway.releases import compare
from gateway.requests import ChatRequest

from . import catalog, db, secrets

COOKIE = "workspace"
SESSION_S = 30 * 86400
LIMITS = {"providers": 12, "routes": 20, "keys": 20}

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
RouteName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=200,
                                         pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


async def same_site(request: Request):
    """The cookie is SameSite=Lax. This header is a second lock: another website cannot send it."""
    if request.method != "GET" and request.headers.get("x-console") != "1":
        raise Problem(403, "This request did not come from the console.")


router = APIRouter(prefix="/api", dependencies=[Depends(same_site)])


def service_of(request: Request):
    return request.app.state.service


async def current(request: Request, service=Depends(service_of)):
    token = request.cookies.get(COOKIE, "")
    row = token and await service.one(
        select(db.workspaces).join(db.sessions, db.sessions.c.workspace_id == db.workspaces.c.id)
        .where((db.sessions.c.token_hash == secrets.fingerprint(token)) & (db.sessions.c.expires_at > db.now())))
    if not row:
        raise Problem(401, "Open a workspace first.")
    return row


Service = Annotated[object, Depends(service_of)]
Workspace = Annotated[dict, Depends(current)]


async def slow_down(request, service, action, limit, seconds):
    address = request.headers.get("x-forwarded-for", request.client.host).split(",")[0].strip()
    redis, key = service.store.r, f"tries:{action}:{address}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, seconds)
    if count > limit:
        raise Problem(429, "Too many tries. Wait a while and try again.")


async def sign_in(request, response, service, workspace_id):
    token = secrets.token()
    await service.write(insert(db.sessions).values(workspace_id=workspace_id, token_hash=secrets.fingerprint(token),
                                                   expires_at=db.now() + SESSION_S))
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, token, max_age=SESSION_S, httponly=True, secure=secure, samesite="lax", path="/api")


def describe(workspace, service):
    return {"name": workspace["name"], "email": workspace["email"], "keep_text": workspace["keep_text"],
            "temporary": service.temporary}


# ---- workspace and account
@router.post("/guest")
async def open_guest(request: Request, response: Response, service: Service):
    await slow_down(request, service, "guest", 20, 3600)
    workspace = {"id": db.new_id(), "name": "My workspace", "email": None, "keep_text": False}
    simulated = {slot: db.new_id() for slot in catalog.SIMULATED}
    await service.write(
        insert(db.workspaces).values(**workspace),
        insert(db.providers).values([
            {"id": id_, "workspace_id": workspace["id"], "name": catalog.SIMULATED[slot][0], "kind": slot,
             "created_at": db.now(), "sealed_key": None, "key_hint": None} for slot, id_ in simulated.items()]),
        insert(db.routes).values(
            workspace_id=workspace["id"], name="main", hedge=True, cache=False, learn=False,
            targets=[{"provider_id": simulated[slot], "model": model, "input_per_m": low, "output_per_m": high}
                     for slot, (_, model, low, high) in catalog.SIMULATED.items()]),
        # The playground runs on its own key. Nobody knows this key, so it cannot be used from outside.
        insert(db.keys).values(workspace_id=workspace["id"], name="Playground", hint="", internal=True,
                               key_hash=secrets.fingerprint(secrets.token()), rpm=600, budget_usd=20.0),
        insert(db.events).values(workspace_id=workspace["id"], kind="created", text="Workspace opened"))
    await sign_in(request, response, service, workspace["id"])
    return describe(workspace, service)


class Account(Form):
    email: Email
    password: str = Field(min_length=10, max_length=200)


@router.post("/account")
async def save_account(body: Account, request: Request, workspace: Workspace, service: Service):
    await slow_down(request, service, "account", 10, 3600)
    if workspace["email"]:
        raise Problem(409, "This workspace already has an account.")
    try:
        await service.write(update(db.workspaces).where(db.workspaces.c.id == workspace["id"])
                            .values(email=body.email, password=secrets.hash_password(body.password)))
    except IntegrityError:
        raise Problem(409, "This e-mail address already has a workspace. Sign in instead.")
    return describe({**workspace, "email": body.email}, service)


@router.post("/login")
async def login(body: Account, request: Request, response: Response, service: Service):
    await slow_down(request, service, "login", 10, 900)
    workspace = await service.one(select(db.workspaces).where(db.workspaces.c.email == body.email))
    if not secrets.check_password(body.password, workspace and workspace["password"]):
        raise Problem(401, "The e-mail address or the password is wrong.")
    await sign_in(request, response, service, workspace["id"])
    return describe(workspace, service)


@router.post("/logout")
async def logout(request: Request, response: Response, service: Service):
    token = request.cookies.get(COOKIE, "")
    await service.write(delete(db.sessions).where(db.sessions.c.token_hash == secrets.fingerprint(token)))
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


@router.get("/me")
async def me(workspace: Workspace, service: Service):
    return describe(workspace, service)


class Settings(Form):
    name: Name
    keep_text: bool


@router.put("/settings")
async def save_settings(body: Settings, workspace: Workspace, service: Service):
    queries = [update(db.workspaces).where(db.workspaces.c.id == workspace["id"]).values(**body.model_dump())]
    if not body.keep_text:  # switching it off also removes what was kept
        queries.append(update(db.requests).where(db.requests.c.workspace_id == workspace["id"])
                       .values(question=None, answer=None))
    await service.write(*queries)
    service.forget(workspace["id"])
    return describe({**workspace, **body.model_dump()}, service)


@router.delete("/workspace")
async def delete_workspace(workspace: Workspace, response: Response, service: Service):
    await service.write(delete(db.workspaces).where(db.workspaces.c.id == workspace["id"]))
    service.forget(workspace["id"])
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


# ---- helpers for lists
def mine(table, workspace, id_=None):
    condition = table.c.workspace_id == workspace["id"]
    return condition & (table.c.id == id_) if id_ else condition


async def not_full(service, table, workspace, limit):
    count = await service.one(select(func.count().label("n")).where(mine(table, workspace)))
    if count["n"] >= limit:
        raise Problem(409, f"A workspace can have {limit} of these.")


async def find(service, table, workspace, id_, what):
    row = await service.one(select(table).where(mine(table, workspace, id_)))
    if not row:
        raise Problem(404, f"This {what} does not exist any more.")
    return row


# ---- providers
class NewProvider(Form):
    kind: Literal[tuple(catalog.KINDS)]
    name: Name
    key: str = Field(min_length=8, max_length=400)


def show_provider(p):
    return {k: p[k] for k in ("id", "name", "kind", "key_hint")} | {"simulated": p["kind"] in catalog.SIMULATED}


@router.get("/providers")
async def list_providers(workspace: Workspace, service: Service):
    rows = await service.rows(select(db.providers).where(mine(db.providers, workspace)).order_by(db.providers.c.created_at))
    return {"providers": [show_provider(p) for p in rows],
            "kinds": [{"kind": k, "title": v["title"], "keys": v["keys"]} for k, v in catalog.KINDS.items()]}


@router.post("/providers")
async def add_provider(body: NewProvider, request: Request, workspace: Workspace, service: Service):
    await slow_down(request, service, "provider", 30, 3600)
    await not_full(service, db.providers, workspace, LIMITS["providers"])
    key = body.key.strip()
    try:
        models = await catalog.list_models(request.app.state.client, body.kind, key)
    except catalog.CannotList as e:
        raise Problem(400, str(e))
    row = {"id": db.new_id(), "workspace_id": workspace["id"], "name": body.name, "kind": body.kind,
           "sealed_key": service.safe.seal(key, workspace["id"]), "key_hint": key[-4:]}
    await service.write(insert(db.providers).values(**row))
    await service.add_event(workspace["id"], "provider", f"Provider {body.name} connected")
    service.forget(workspace["id"])
    return show_provider(row) | {"models": len(models)}


@router.get("/providers/{provider_id}/models")
async def provider_models(provider_id: str, request: Request, workspace: Workspace, service: Service):
    p = await find(service, db.providers, workspace, provider_id, "provider")
    if p["kind"] in catalog.SIMULATED:
        _, model, low, high = catalog.SIMULATED[p["kind"]]
        return [{"id": model, "prices": [low, high]}]
    key = service.safe.open(p["sealed_key"], workspace["id"])
    if not key:
        raise Problem(409, "This key can no longer be read. Remove the provider and add it again.")
    try:
        return await catalog.list_models(request.app.state.client, p["kind"], key)
    except catalog.CannotList as e:
        raise Problem(502, str(e))


@router.delete("/providers/{provider_id}")
async def remove_provider(provider_id: str, workspace: Workspace, service: Service):
    p = await find(service, db.providers, workspace, provider_id, "provider")
    used = [r["name"] for r in await service.rows(select(db.routes).where(mine(db.routes, workspace)))
            if any(t["provider_id"] == provider_id for t in r["targets"])
            or (r["release"] and r["release"]["state"] == "running" and r["release"]["target"]["provider_id"] == provider_id)]
    if used:
        raise Problem(409, f"{p['name']} is still used by the route {', '.join(used)}. Take it off the route first.")
    await service.write(delete(db.providers).where(mine(db.providers, workspace, provider_id)))
    await service.add_event(workspace["id"], "provider", f"Provider {p['name']} removed")
    service.forget(workspace["id"])
    return {"ok": True}


# ---- routes
class RouteTarget(Form):
    provider_id: str = Field(max_length=32)
    model: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[\w.:/@-]{1,120}$")]
    input_per_m: float = Field(ge=0, le=10000)
    output_per_m: float = Field(ge=0, le=10000)


class RouteForm(Form):
    name: RouteName
    targets: list[RouteTarget] = Field(min_length=1, max_length=8)
    hedge: bool = False
    cache: bool = False
    learn: bool = False


def show_route(r):
    release = r.get("release")
    return {k: r[k] for k in ("id", "name", "targets", "hedge", "cache", "learn")} | {
        "release": {k: release[k] for k in ("id", "state", "target", "share")} if release else None}


async def check_targets(service, workspace, body):
    known = {p["id"] for p in await service.rows(select(db.providers.c.id).where(mine(db.providers, workspace)))}
    if any(t.provider_id not in known for t in body.targets):
        raise Problem(400, "One of the providers does not exist any more.")
    lines = [(t.provider_id, t.model) for t in body.targets]
    if len(set(lines)) < len(lines):
        raise Problem(400, "The same model is on this route twice.")


@router.get("/routes")
async def list_routes(workspace: Workspace, service: Service):
    return [show_route(r) for r in await service.rows(
        select(db.routes).where(mine(db.routes, workspace)).order_by(db.routes.c.created_at, db.routes.c.name))]


@router.post("/routes")
async def add_route(body: RouteForm, workspace: Workspace, service: Service):
    await not_full(service, db.routes, workspace, LIMITS["routes"])
    await check_targets(service, workspace, body)
    row = {"id": db.new_id(), "workspace_id": workspace["id"], **body.model_dump()}
    try:
        await service.write(insert(db.routes).values(**row))
    except IntegrityError:
        raise Problem(409, f"There is already a route named {body.name}.")
    await service.add_event(workspace["id"], "route", f"Route {body.name} created")
    service.forget(workspace["id"])
    return show_route(row)


@router.put("/routes/{route_id}")
async def save_route(route_id: str, body: RouteForm, workspace: Workspace, service: Service):
    old = await find(service, db.routes, workspace, route_id, "route")
    await check_targets(service, workspace, body)
    if body.learn and old["release"] and old["release"]["state"] == "running":
        raise Problem(409, "Votes cannot choose the line while a new line is on trial. Stop the trial first.")
    try:
        await service.write(update(db.routes).where(mine(db.routes, workspace, route_id)).values(**body.model_dump()))
    except IntegrityError:
        raise Problem(409, f"There is already a route named {body.name}.")
    await service.add_event(workspace["id"], "route", f"Route {body.name} changed")
    service.forget(workspace["id"])
    return show_route({**old, **body.model_dump()})


@router.delete("/routes/{route_id}")
async def remove_route(route_id: str, workspace: Workspace, service: Service):
    r = await find(service, db.routes, workspace, route_id, "route")
    await service.write(delete(db.routes).where(mine(db.routes, workspace, route_id)))
    await service.add_event(workspace["id"], "route", f"Route {r['name']} deleted")
    service.forget(workspace["id"])
    return {"ok": True}


# ---- trying a new line on a small share of the traffic
class ReleaseForm(Form):
    target: RouteTarget
    share: float = Field(0.1, ge=0.01, le=0.5)
    slow_ms: int = Field(2000, ge=50, le=60000)


async def show_release(request, route):
    release = route["release"]
    if not release:
        return None
    counts = await request.app.state.releases.counts(release["id"])
    state, checks = compare(counts)
    if release["state"] == "running":
        release = {**release, "checks": checks, "ready": state == "ready"}
    return {**release, "average": {arm: {
        "ms": round(c["ms"] / (c["n"] - c["failed"])) if c["n"] > c["failed"] else None,
        "cost_usd": c["cost"] / c["n"] / 1e6 if c["n"] else None} for arm, c in counts.items()}}


@router.get("/routes/{route_id}/release")
async def get_release(route_id: str, request: Request, workspace: Workspace, service: Service):
    return await show_release(request, await find(service, db.routes, workspace, route_id, "route"))


@router.post("/routes/{route_id}/release")
async def start_release(route_id: str, body: ReleaseForm, request: Request, workspace: Workspace, service: Service):
    route = await find(service, db.routes, workspace, route_id, "route")
    if route["release"] and route["release"]["state"] == "running":
        raise Problem(409, "This route already has a new line on trial.")
    if route["learn"]:
        raise Problem(409, "This route lets votes choose the line. Switch that off to try a new line.")
    await find(service, db.providers, workspace, body.target.provider_id, "provider")
    first = route["targets"][0]
    if (first["provider_id"], first["model"]) == (body.target.provider_id, body.target.model):
        raise Problem(400, "This model is already the first line.")
    if len(route["targets"]) >= 8 and body.target.model not in [t["model"] for t in route["targets"]]:
        raise Problem(400, "A route can have 8 lines. Take one off first.")
    release = {"id": db.new_id(), "state": "running", "started_at": db.now(), **body.model_dump()}
    await service.write(update(db.routes).where(mine(db.routes, workspace, route_id)).values(release=release))
    await service.add_event(workspace["id"], "release", f"{body.target.model} gets {body.share:.0%} of {route['name']}")
    service.forget(workspace["id"])
    return await show_release(request, {**route, "release": release})


class EndRelease(Form):
    promote: bool


@router.post("/routes/{route_id}/release/end")
async def end_release(route_id: str, body: EndRelease, request: Request, workspace: Workspace, service: Service):
    route = await find(service, db.routes, workspace, route_id, "route")
    release = route["release"] or {}
    _, checks = compare(await request.app.state.releases.counts(release.get("id", "")))
    state = "promoted" if body.promote else "stopped"
    if not await service.end_release(workspace["id"], route_id, release.get("id"), state, checks):
        raise Problem(409, "This trial has already ended.")
    await service.add_event(workspace["id"], "release", f"{release['target']['model']} {'is now the first line of' if body.promote else 'was taken off'} {route['name']}")
    return show_route(await find(service, db.routes, workspace, route_id, "route"))


# ---- gateway keys
class NewKey(Form):
    name: Name
    rpm: int = Field(60, ge=1, le=600)
    budget_usd: float = Field(5, gt=0, le=1000)
    mask: bool = True
    batch: bool = False
    days: int | None = Field(None, ge=1, le=365)


@router.get("/keys")
async def list_keys(workspace: Workspace, service: Service):
    k, r = db.keys.c, db.requests.c
    month = func.coalesce(func.sum(r.cost), 0).label("spent")
    start = _month_start()
    rows = await service.rows(
        select(k.id, k.name, k.hint, k.rpm, k.budget_usd, k.mask, k.batch, k.expires_at, k.revoked_at, k.used_at,
               k.created_at, month, func.count(r.id).label("requests"))
        .select_from(db.keys.outerjoin(db.requests, and_(r.key_id == k.id, r.at_ms >= start)))
        .where(mine(db.keys, workspace) & ~k.internal).group_by(*db.keys.c).order_by(k.created_at.desc()))
    return [{**row, "spent": int(row["spent"]) / 1e6} for row in rows]


def _month_start():
    t = time.gmtime()
    return calendar.timegm((t.tm_year, t.tm_mon, 1, 0, 0, 0)) * 1000


@router.post("/keys")
async def add_key(body: NewKey, workspace: Workspace, service: Service):
    await not_full(service, db.keys, workspace, LIMITS["keys"] + 1)
    key = secrets.token("gw_")
    await service.write(insert(db.keys).values(
        workspace_id=workspace["id"], name=body.name, key_hash=secrets.fingerprint(key), hint=key[-4:],
        rpm=body.rpm, budget_usd=body.budget_usd, mask=body.mask, batch=body.batch, internal=False,
        expires_at=db.now() + body.days * 86400 if body.days else None))
    await service.add_event(workspace["id"], "key", f"Key {body.name} created")
    return {"key": key}  # shown once; only its fingerprint is stored


@router.delete("/keys/{key_id}")
async def revoke_key(key_id: str, workspace: Workspace, service: Service):
    k = await find(service, db.keys, workspace, key_id, "key")
    if k["internal"]:
        raise Problem(404, "This key does not exist any more.")
    await service.write(update(db.keys).where(mine(db.keys, workspace, key_id) & db.keys.c.revoked_at.is_(None))
                        .values(revoked_at=db.now()))
    await service.add_event(workspace["id"], "key", f"Key {k['name']} revoked")
    service.forget(workspace["id"])
    return {"ok": True}


# ---- history
def show_request(r):
    attempts = [dict(zip(("target", "outcome", "ms", "at"), a)) for a in r["attempts"]]
    return {**{k: r[k] for k in ("id", "at_ms", "route", "status", "target", "ms", "tokens_in", "tokens_out", "rescued",
                                 "streamed", "masked", "question", "answer")},
            "cost_usd": r["cost"] / 1e6, "saved_usd": r["saved"] / 1e6, "attempts": attempts, "key": r["key_name"]}


@router.get("/requests")
async def list_requests(workspace: Workspace, service: Service, before: int | None = None, route: str | None = None,
                        show: Literal["all", "failed", "rescued", "cached"] = "all"):
    r = db.requests.c
    condition = mine(db.requests, workspace)
    if before:
        condition &= r.at_ms < before
    if route:
        condition &= r.route == route
    if show != "all":
        condition &= {"failed": r.status != "ok", "rescued": r.rescued & (r.status == "ok"), "cached": r.target == "cache"}[show]
    rows = await service.rows(
        select(db.requests, db.keys.c.name.label("key_name"))
        .select_from(db.requests.outerjoin(db.keys, db.keys.c.id == r.key_id))
        .where(condition).order_by(r.at_ms.desc()).limit(50))
    return [show_request(row) for row in rows]


@router.get("/stats")
async def stats(workspace: Workspace, service: Service, period: Literal["15m", "24h", "7d", "30d"] = "24h"):
    length, step = {"15m": (900, 30), "24h": (86400, 3600), "7d": (7 * 86400, 6 * 3600), "30d": (30 * 86400, 86400)}[period]
    first = (db.now() // step + 1) * step - length
    r = db.requests.c
    rows = await service.rows(select(r.at_ms, r.status, r.target, r.ms, r.cost, r.saved, r.rescued, r.attempts)
                              .where(mine(db.requests, workspace) & (r.at_ms >= first * 1000))
                              .order_by(r.at_ms.desc()).limit(20000))
    return summarise([(x["at_ms"] // 1000, x) for x in rows], first, step, length // step)


@router.get("/events")
async def list_events(workspace: Workspace, service: Service):
    return await service.rows(select(db.events.c.id, db.events.c.created_at, db.events.c.kind, db.events.c.text)
                              .where(mine(db.events, workspace)).order_by(db.events.c.created_at.desc()).limit(30))


# ---- live state, the lab and the playground
@router.get("/live")
async def live(request: Request, workspace: Workspace, service: Service):
    """The signals on the map: which lines are open, and what the simulated providers are set to."""
    space, limits = await service.space(workspace["id"]), request.app.state.router.limits
    targets = {t.key: t for chain in space.routes.values() for t in chain} | {
        x.target.key: x.target for x in space.releases.values()}
    simulated = (await request.app.state.client.get(f"{os.environ['SIMULATOR_URL']}/control")).json()
    learned = []
    for route in space.learn & set(space.routes):
        learned += await owner_scores(request.app.state.learner, workspace["id"], route, space.routes[route], KINDS)
    return {"lines": {t.id: {"breaker": await service.store.breaker_state(key), "limit": int(limits[key].limit),
                             "in_use": limits[key].in_use} for key, t in targets.items()},
            "lab": {slot: simulated.get(catalog.simulator_name(workspace["id"], slot), {}).get("mode", "ok")
                    for slot in catalog.SIMULATED},
            "learned": learned}


class LabForm(Form):
    mode: Literal["ok", "slow", "error", "hang", "ratelimit", "cut", "badjson"]


@router.put("/lab/{slot}")
async def set_lab(slot: Literal[tuple(catalog.SIMULATED)], body: LabForm, request: Request, workspace: Workspace):
    await request.app.state.client.post(f"{catalog.simulator_url(workspace['id'], slot)}/control",
                                        json={"mode": body.mode, "private": True})
    return {"mode": body.mode}


@router.post("/playground")
async def playground(body: ChatRequest, request: Request, workspace: Workspace, service: Service):
    team = await service.playground_team(workspace["id"])
    return await request.app.state.answer(body, request, team)


@router.post("/feedback")
async def feedback(request: Request, workspace: Workspace, service: Service):
    body, team = await request.json(), await service.playground_team(workspace["id"])
    if not await request.app.state.vote(str(body.get("id", ""))[:80].removeprefix("chatcmpl-"), team, bool(body.get("good"))):
        raise Problem(404, "This answer already has a vote.")
    return {"saved": True}


async def show_problem(_, e: Problem):
    return JSONResponse({"error": {"message": e.message}}, e.status)
