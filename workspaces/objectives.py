"""Reliability targets: how many requests must be good, how much failure is left, and how fast it is used.

A target of 99.5% allows 5 bad requests in 1000. That is the error budget. While some is left, the
team may take risks, such as a trial of a new model. When it is used up, trials are refused.

Alerts look at the speed, not at single failures. They need two windows at once, a long one that proves
it matters and a short one that proves it is still going on (Google's SRE workbook, chapter 5).
"""
import time

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import case, func, select, update

from gateway.activity import middle

from . import db
from .common import Form, Service, Workspace, find, mine, same_site, tell

BAD = ("all_failed", "broke_mid_stream", "broken_output", "overloaded", "internal_error", "limits_unavailable")
# (long window, short window, speed). At speed 1 the budget lasts exactly the whole period.
WINDOWS = {"fast": (3600, 300, 14.4), "steady": (6 * 3600, 1800, 6)}
MIN_REQUESTS = 20   # one failure among three requests is not news
FREEZE_AFTER = 100

router = APIRouter(prefix="/api/objectives", dependencies=[Depends(same_site)])


class Objective(Form):
    good_pct: float = Field(ge=50, le=99.99)
    within_ms: int = Field(ge=50, le=60000)
    days: int = Field(28, ge=1, le=30)


def counted():
    """Requests refused for the caller's own reasons, such as a used-up budget, say nothing about reliability."""
    return db.requests.c.status.in_(("ok", *BAD))


def is_bad(within_ms):
    r = db.requests.c
    return case(((r.status != "ok") | (r.ms > within_ms), 1), else_=0)


async def health(service, workspace_id, route):
    goal, r, now = route["objective"], db.requests.c, time.time()
    start = (now - goal["days"] * 86400) * 1000
    base = (r.workspace_id == workspace_id) & (r.route == route["name"]) & counted()
    bad, allowed = is_bad(goal["within_ms"]), 1 - goal["good_pct"] / 100
    step = 3600 if goal["days"] <= 2 else 86400
    slot = (r.at_ms // (step * 1000)).label("slot")
    rows = await service.rows(select(slot, func.count().label("total"), func.sum(bad).label("bad"))
                              .where(base & (r.at_ms > start)).group_by(slot).order_by(slot))
    total, failed = sum(x["total"] for x in rows), int(sum(x["bad"] for x in rows))
    used = failed / (total * allowed) if total else 0

    marks = sorted({w for long, short, _ in WINDOWS.values() for w in (long, short)})
    recent = [case((r.at_ms > (now - w) * 1000, 1), else_=0) for w in marks]
    got = await service.one(select(*(func.sum(x).label(f"n{w}") for x, w in zip(recent, marks)),
                                   *(func.sum(x * bad).label(f"b{w}") for x, w in zip(recent, marks)))
                            .where(base & (r.at_ms > (now - marks[-1]) * 1000)))
    speed = {w: (int(got[f"b{w}"]) / int(got[f"n{w}"]) / allowed if got[f"n{w}"] else 0) for w in marks}
    alarm = next((name for name, (long, short, limit) in WINDOWS.items()
                  if int(got[f"n{long}"] or 0) >= MIN_REQUESTS and speed[long] >= limit and speed[short] >= limit), None)
    state = "no_data" if not total else "used_up" if used >= 1 else alarm or "ok"

    # Left over after each day or hour, as a share of the whole budget.
    lost, line = 0, []
    for x in rows:
        lost += int(x["bad"])
        line.append({"at": x["slot"] * step, "left": 1 - lost / (total * allowed), "bad": int(x["bad"]), "total": x["total"]})
    return {"total": total, "bad": failed, "good_pct_now": 100 * (1 - failed / total) if total else None, "used": used,
            "allowed": total * allowed, "alarm": alarm, "state": state, "line": line, "step": step,
            "speed": {"5m": speed[300], "30m": speed[1800], "1h": speed[3600], "6h": speed[21600]}}


async def causes(service, workspace_id, route):
    """Which line the bad requests can be traced to."""
    goal, r = route["objective"], db.requests.c
    rows = await service.rows(select(r.status, r.ms, r.attempts).where(
        (r.workspace_id == workspace_id) & (r.route == route["name"]) & counted() & (is_bad(goal["within_ms"]) == 1)
        & (r.at_ms > (time.time() - goal["days"] * 86400) * 1000)).order_by(r.at_ms.desc()).limit(2000))
    found = {}
    for x in rows:
        # The attempt that took the most time is what the user waited for.
        worst = max((a for a in x["attempts"] if a[1] != "breaker_open"), key=lambda a: a[2], default=None)
        name = (worst[0], "slow" if worst[1] == "ok" else worst[1]) if worst else ("No line was open", x["status"])
        found[name] = found.get(name, 0) + 1
    return [{"line": line, "outcome": outcome, "count": n} for (line, outcome), n in sorted(found.items(), key=lambda x: -x[1])[:6]]


async def used_up(service, workspace_id, route):
    if not route["objective"]:
        return False
    h = await health(service, workspace_id, route)
    return h["total"] >= FREEZE_AFTER and h["used"] >= 1


@router.get("")
async def list_objectives(workspace: Workspace, service: Service):
    r, found = db.requests.c, []
    for route in await service.rows(select(db.routes).where(mine(db.routes, workspace)).order_by(db.routes.c.created_at)):
        shown = {"route_id": route["id"], "route": route["name"], "objective": route["objective"]}
        if route["objective"]:
            shown |= {"health": await health(service, workspace["id"], route), "causes": await causes(service, workspace["id"], route)}
        else:  # something to start from
            times = [x["ms"] for x in await service.rows(select(r.ms).where(
                mine(db.requests, workspace) & (r.route == route["name"]) & (r.status == "ok")).order_by(r.at_ms.desc()).limit(1000))]
            shown["usual_ms"] = middle(times, .99)
        found.append(shown)
    return found


@router.put("/{route_id}")
async def set_objective(route_id: str, body: Objective, workspace: Workspace, service: Service):
    route = await find(service, db.routes, workspace, route_id, "route")
    await service.write(update(db.routes).where(mine(db.routes, workspace, route_id)).values(objective=body.model_dump()))
    await tell(service, workspace, "objective", f"Target of {route['name']}: {body.good_pct:g}% good within {body.within_ms} ms")
    return {"ok": True}


@router.delete("/{route_id}")
async def remove_objective(route_id: str, workspace: Workspace, service: Service):
    route = await find(service, db.routes, workspace, route_id, "route")
    await service.write(update(db.routes).where(mine(db.routes, workspace, route_id)).values(objective=None))
    await tell(service, workspace, "objective", f"Target of {route['name']} removed")
    return {"ok": True}
