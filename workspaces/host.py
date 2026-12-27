"""The host's page: who has an account here and how much they use it.

A host is whoever signs in with a Google account whose address is in HOST_EMAILS. An address typed in with a
password proves nothing, so it never counts. The host can also delete an account (people.py). The page shows no questions, answers, keys or passwords.
"""
import os
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select

from . import db, profile
from .common import INTERNAL, Problem, Service, Workspace, same_site

DAY = 86400
PAGE = 50


def plain(email):
    """Gmail ignores dots, so a.b@gmail.com and ab@gmail.com are one mailbox."""
    name, _, place = email.strip().lower().partition("@")
    return f"{name.replace('.', '')}@{place}" if place == "gmail.com" else f"{name}@{place}"


def is_host(proven_email):
    hosts = {plain(e) for e in os.getenv("HOST_EMAILS", "").split(",") if "@" in e}
    return bool(proven_email) and plain(proven_email) in hosts


async def host_only(workspace: Workspace, service: Service):
    g = db.google_accounts.c
    google = workspace["person_id"] and await service.one(select(g.email).where(g.person_id == workspace["person_id"]))
    if not google or not is_host(google["email"]):
        raise Problem(404, "This page does not exist.")


router = APIRouter(prefix="/api/host", dependencies=[Depends(same_site), Depends(host_only)])


async def count(service, table, *conditions):
    return (await service.one(select(func.count().label("n")).select_from(table).where(*conditions)))["n"]


@router.get("/summary")
async def summary(service: Service):
    now = db.now()
    p, w, r = db.people.c, db.workspaces.c, db.requests.c
    used = await service.one(select(func.count().label("n"), func.count(r.workspace_id.distinct()).label("by"),
                                    func.sum(case((r.status == "ok", 1), else_=0)).label("ok"), func.sum(r.cost).label("cost"))
                             .where((r.created_at > now - 30 * DAY) & (r.route != INTERNAL)))
    joined = [row["created_at"] for row in await service.rows(select(p.created_at).where(p.created_at > now - 30 * DAY))]
    first = now - 30 * DAY
    days = [0] * 30
    for at in joined:
        days[min(29, max(0, (at - first) // DAY))] += 1
    return {
        "customers": await count(service, db.people), "new_7d": sum(at > now - 7 * DAY for at in joined),
        "active_7d": await count(service, db.people, p.seen_at > now - 7 * DAY),
        "recruiters_7d": await count(service, db.workspaces, w.recruiter.is_(True), w.created_at > now - 7 * DAY),
        "requests_30d": used["n"], "answered_30d": int(used["ok"] or 0), "workspaces_used_30d": used["by"], "cost_30d_usd": int(used["cost"] or 0) / 1e6,
        "step": DAY, "days": [{"start": first + i * DAY, "joined": n} for i, n in enumerate(days)]}


async def usage(service, condition):
    """Requests of the last 30 days for each workspace."""
    r = db.requests.c
    rows = await service.rows(select(r.workspace_id, func.count().label("requests"), func.sum(case((r.status == "ok", 1), else_=0)).label("answered"),
                                     func.sum(r.cost).label("cost"), func.max(r.created_at).label("last"))
                              .where(condition & (r.created_at > db.now() - 30 * DAY) & (r.route != INTERNAL)).group_by(r.workspace_id))
    return {u["workspace_id"]: {"requests": u["requests"], "answered": int(u["answered"]), "cost_usd": int(u["cost"]) / 1e6, "last_request": u["last"]} for u in rows}


async def with_details(service, people):
    ids = [p["id"] for p in people]
    pr, g, f, m = db.profiles.c, db.google_accounts.c, db.second_factors.c, db.members.c
    profiles = {x["person_id"]: x for x in await service.rows(select(pr.person_id, pr.details, pr.photo_at).where(pr.person_id.in_(ids)))}
    google = {x["person_id"]: x["email"] for x in await service.rows(select(g.person_id, g.email).where(g.person_id.in_(ids)))}
    codes = {x["person_id"] for x in await service.rows(select(f.person_id).where(f.person_id.in_(ids) & f.confirmed_at.is_not(None)))}
    owned = await service.rows(select(m.person_id, m.workspace_id).where(m.person_id.in_(ids) & (m.role == "owner")))
    used = await usage(service, db.requests.c.workspace_id.in_({x["workspace_id"] for x in owned}))
    found = []
    for p in people:
        own = [x["workspace_id"] for x in owned if x["person_id"] == p["id"]]
        known = profiles.get(p["id"], {})
        found.append({"id": p["id"], "email": p["email"], "since": p["created_at"], "seen_at": p["seen_at"], "paused": bool(p["paused_at"]),
                      "details": {**profile.Profile().model_dump(), **known.get("details", {})}, "photo": known.get("photo_at"),
                      "google": p["id"] in google, "second_step": p["id"] in codes, "host": is_host(google.get(p["id"])), "workspaces": len(own),
                      "requests": sum(used[w]["requests"] for w in own if w in used), "cost_usd": sum(used[w]["cost_usd"] for w in own if w in used)})
    return found


@router.get("/customers")
async def customers(service: Service, search: Annotated[str, Query(max_length=100)] = "", page: Annotated[int, Query(ge=0, le=100000)] = 0):
    p, pr = db.people.c, db.profiles.c
    wanted = []
    if text := search.strip().lower():
        named = select(pr.person_id).where(func.lower(pr.details["name"].as_string()).contains(text, autoescape=True))
        wanted = [or_(p.email.contains(text, autoescape=True), p.id.in_(named))]
    rows = await service.rows(select(p.id, p.email, p.created_at, p.seen_at, p.paused_at).where(*wanted).order_by(p.created_at.desc(), p.id).limit(PAGE).offset(page * PAGE))
    return {"total": await count(service, db.people, *wanted), "page_size": PAGE, "customers": await with_details(service, rows)}


async def person_of(service, person_id):
    p = db.people.c
    person = await service.one(select(p.id, p.email, p.created_at, p.seen_at, p.paused_at).where(p.id == person_id))
    if not person:
        raise Problem(404, "This account does not exist any more.")
    return person


@router.get("/customers/{person_id}")
async def customer(person_id: str, service: Service):
    known, = await with_details(service, [await person_of(service, person_id)])
    m, w, pv = db.members.c, db.workspaces.c, db.providers.c
    places = await service.rows(select(w.id, w.name, m.role, w.created_at).select_from(db.members.join(db.workspaces, w.id == m.workspace_id))
                                .where(m.person_id == person_id).order_by(m.created_at, w.id))
    ids = [x["id"] for x in places]
    used = await usage(service, db.requests.c.workspace_id.in_(ids))
    connected = await service.rows(select(pv.workspace_id, pv.name).where(pv.workspace_id.in_(ids) & pv.kind.not_in(("alpha", "beta", "gamma"))).order_by(pv.name))
    size = {x["workspace_id"]: x["n"] for x in await service.rows(select(m.workspace_id, func.count().label("n")).where(m.workspace_id.in_(ids)).group_by(m.workspace_id))}
    e = db.events.c
    did = await service.rows(select(e.id, e.text, e.created_at).where(e.workspace_id.in_(ids) & (e.who == known["email"])).order_by(e.created_at.desc()).limit(20))
    nothing = {"requests": 0, "answered": 0, "cost_usd": 0, "last_request": None}
    return {**known, "events": did, "places": [
        {**x, "members": size[x["id"]], "providers": [c["name"] for c in connected if c["workspace_id"] == x["id"]], **used.get(x["id"], nothing)} for x in places]}


@router.get("/customers/{person_id}/photo")
async def photo(person_id: str, service: Service):
    return await profile.send_photo(service, person_id)
