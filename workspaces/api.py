"""The console's API for providers, routes, trials, keys and the request log."""
import csv
import io
import os
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import Field, StringConstraints
from sqlalchemy import and_, delete, func, insert, select, tuple_, update
from sqlalchemy.exc import IntegrityError

from gateway.activity import summarise
from gateway.learner import KINDS, owner_scores
from gateway.releases import compare
from gateway.requests import ChatRequest

from . import catalog, company, db, objectives, secrets
from .common import INTERNAL, Form, Name, Problem, Service, Workspace, find, mine, not_full, same_site, slow_down, tell

LIMITS = {"providers": 12, "routes": 20, "keys": 20}

RouteName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]

router = APIRouter(prefix="/api", dependencies=[Depends(same_site)])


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
    await tell(service, workspace, "provider", f"Provider {body.name} connected")
    await service.forget(workspace["id"])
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
    await tell(service, workspace, "provider", f"Provider {p['name']} removed")
    await service.forget(workspace["id"])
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
    service.later(company.team_of(service, workspace))  # ready before the first question in the playground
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
    await tell(service, workspace, "route", f"Route {body.name} created")
    await service.forget(workspace["id"])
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
    await tell(service, workspace, "route", f"Route {body.name} changed")
    await service.forget(workspace["id"])
    return show_route({**old, **body.model_dump()})


@router.delete("/routes/{route_id}")
async def remove_route(route_id: str, workspace: Workspace, service: Service):
    r = await find(service, db.routes, workspace, route_id, "route")
    await service.write(delete(db.routes).where(mine(db.routes, workspace, route_id)))
    await tell(service, workspace, "route", f"Route {r['name']} deleted")
    await service.forget(workspace["id"])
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
    if await objectives.used_up(service, workspace["id"], route):
        raise Problem(409, "The error budget of this route is used up. Repair it first, or change its target under Reliability.")
    release = {"id": db.new_id(), "state": "running", "started_at": db.now(), **body.model_dump()}
    await service.write(update(db.routes).where(mine(db.routes, workspace, route_id)).values(release=release))
    await tell(service, workspace, "release", f"{body.target.model} gets {body.share:.0%} of {route['name']}")
    await service.forget(workspace["id"])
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
    await tell(service, workspace, "release", f"{release['target']['model']} {'is now the first line of' if body.promote else 'was taken off'} {route['name']}")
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
    start = service.month_start_ms()
    rows = await service.rows(
        select(k.id, k.name, k.hint, k.rpm, k.budget_usd, k.mask, k.batch, k.expires_at, k.revoked_at, k.used_at,
               k.created_at, month, func.count(r.id).label("requests"))
        .select_from(db.keys.outerjoin(db.requests, and_(r.key_id == k.id, r.at_ms >= start)))
        .where(mine(db.keys, workspace) & ~k.internal & k.person_id.is_(None)).group_by(*db.keys.c).order_by(k.created_at.desc()))
    return [{**row, "spent": int(row["spent"]) / 1e6} for row in rows]


@router.post("/keys")
async def add_key(body: NewKey, workspace: Workspace, service: Service):
    k = db.keys.c
    apps = await service.one(select(func.count().label("n")).where(mine(db.keys, workspace) & ~k.internal & k.person_id.is_(None)))
    if apps["n"] >= LIMITS["keys"]:
        raise Problem(409, f"A workspace can have {LIMITS['keys']} of these.")
    key = secrets.token("gw_")
    await service.write(insert(db.keys).values(
        workspace_id=workspace["id"], name=body.name, key_hash=secrets.fingerprint(key), hint=key[-4:],
        rpm=body.rpm, budget_usd=body.budget_usd, mask=body.mask, batch=body.batch, internal=False,
        expires_at=db.now() + body.days * 86400 if body.days else None))
    await tell(service, workspace, "key", f"Key {body.name} created")
    return {"key": key}  # shown once; only its fingerprint is stored


@router.delete("/keys/{key_id}")
async def revoke_key(key_id: str, workspace: Workspace, service: Service):
    k = await find(service, db.keys, workspace, key_id, "key")
    if k["internal"] or k["person_id"]:
        raise Problem(404, "This key does not exist any more.")
    await service.write(update(db.keys).where(mine(db.keys, workspace, key_id) & db.keys.c.revoked_at.is_(None))
                        .values(revoked_at=db.now()))
    await tell(service, workspace, "key", f"Key {k['name']} revoked")
    await service.forget(workspace["id"])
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
    condition &= r.route == route if route else r.route != INTERNAL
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
                              .where(mine(db.requests, workspace) & (r.at_ms >= first * 1000) & (r.route != INTERNAL))
                              .order_by(r.at_ms.desc()).limit(20000))
    return summarise([(x["at_ms"] // 1000, x) for x in rows], first, step, length // step)


@router.get("/events")
async def list_events(workspace: Workspace, service: Service, before: int | None = None, limit: int = Query(30, ge=1, le=100)):
    e = db.events.c
    condition = mine(db.events, workspace) & (e.created_at < before) if before else mine(db.events, workspace)
    return await service.rows(select(e.id, e.created_at, e.kind, e.text, e.who).where(condition)
                              .order_by(e.created_at.desc(), e.id).limit(limit))


@router.get("/requests.csv")
async def export_requests(workspace: Workspace, service: Service):
    """The last 30 days as a table for a spreadsheet, sent in pieces so that a big log needs little memory."""
    r = db.requests.c
    columns = ["time", "route", "key", "status", "answered_by", "ms", "tokens_in", "tokens_out", "cost_usd"]

    def safe(v):  # a spreadsheet would run a text that starts like a formula
        return f"'{v}" if isinstance(v, str) and v[:1] in "=+-@\t\r" else v

    async def lines():
        out, last = io.StringIO(), None
        csv.writer(out).writerow(columns)
        while True:
            yield out.getvalue()
            out = io.StringIO()
            condition = mine(db.requests, workspace) & (r.route != INTERNAL)
            if last:
                condition &= tuple_(r.at_ms, r.id) < tuple_(*last)
            rows = await service.rows(
                select(r.id, r.at_ms, r.route, db.keys.c.name.label("key"), r.status, r.target, r.ms, r.tokens_in, r.tokens_out, r.cost)
                .select_from(db.requests.outerjoin(db.keys, db.keys.c.id == r.key_id))
                .where(condition).order_by(r.at_ms.desc(), r.id.desc()).limit(1000))
            if not rows:
                return
            last = rows[-1]["at_ms"], rows[-1]["id"]
            csv.writer(out).writerows([
                time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(x["at_ms"] // 1000)), x["route"], safe(x["key"]), x["status"], safe(x["target"]),
                x["ms"], x["tokens_in"], x["tokens_out"], f"{x['cost'] / 1e6:.6f}"] for x in rows)
    return StreamingResponse(lines(), media_type="text/csv", headers={"content-disposition": 'attachment; filename="requests.csv"'})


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
    team = await company.team_of(service, workspace)
    return await request.app.state.answer(body, request, team)


@router.post("/feedback")
async def feedback(request: Request, workspace: Workspace, service: Service):
    body, team = await request.json(), await company.team_of(service, workspace)
    if not await request.app.state.vote(str(body.get("id", ""))[:80].removeprefix("chatcmpl-"), team, bool(body.get("good"))):
        raise Problem(404, "This answer already has a vote.")
    return {"saved": True}
