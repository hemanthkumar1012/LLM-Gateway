"""The design studio: what every other design of a route would have done with the same traffic."""
import asyncio
import time

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from . import db, planner
from .api import INTERNAL
from .common import Problem, Service, Workspace, find, mine, same_site, slow_down, tell

DAYS, LOG_ROWS, CALLS = 7, 20000, 40
QUESTIONS = ["Reply with one short sentence about", "Name one fact about", "Give one everyday use of"]
THINGS = ["trains", "tea", "the moon", "bridges", "cotton", "clocks", "rice", "salt", "maps", "glass", "monsoons", "paper", "bicycles", "honey"]

router = APIRouter(prefix="/api/designs", dependencies=[Depends(same_site)])


async def lines_of(service, workspace, route):
    """The route's lines as the gateway sees them, paired with the console's own description."""
    ready = await service.ready_providers(workspace["id"])
    return [(t, f"{ready[t['provider_id']].name}/{t['model']}") for t in route["targets"] if t["provider_id"] in ready]


@router.get("/{route_id}")
async def designs(route_id: str, request: Request, workspace: Workspace, service: Service, down: list[str] = Query([], max_length=8)):
    route = await find(service, db.routes, workspace, route_id, "route")
    pairs = await lines_of(service, workspace, route)
    r = db.requests.c
    rows = await service.rows(select(r.at_ms, r.route, r.status, r.target, r.tokens_in, r.tokens_out, r.attempts).where(
        mine(db.requests, workspace) & (r.at_ms > (time.time() - DAYS * 86400) * 1000)).order_by(r.at_ms.desc()).limit(LOG_ROWS))
    answers = [x for x in rows if x["route"] == route["name"] and x["status"] == "ok" and x["target"] != "cache"]
    # Prices are compared on the traffic this route really has.
    tokens = [round(sum(x[k] for x in answers) / len(answers)) if answers else 200 for k in ("tokens_in", "tokens_out")]

    def price(t, tokens_in, tokens_out):
        return (tokens_in * t["input_per_m"] + tokens_out * t["output_per_m"]) / 1e6
    lines = [planner.Line(name, price(t, *tokens), price(t, tokens[0], 0)) for t, name in pairs]
    for x in rows:
        x["main"] = x["route"] == route["name"] and x["target"] != "cache"
    s, objective = service.store.s, route["objective"] or {"good_pct": 99, "within_ms": 3000}
    rules = planner.Rules(s.attempt_timeout_s * 1000, s.route_deadline_s * 1000, s.hedge_min_s * 1000, s.hedge_ratio)
    result = await asyncio.to_thread(planner.plan, lines, rows, (tuple(range(len(lines))), route["hedge"]), rules, objective["within_ms"], down)
    return {**result, "route": route["name"], "requests": sum(x["main"] for x in rows), "tokens": tokens, "within_ms": objective["within_ms"],
            "good_pct": objective["good_pct"], "has_objective": bool(route["objective"])}


@router.post("/{route_id}/measure")
async def measure(route_id: str, request: Request, workspace: Workspace, service: Service):
    """A backup is seldom asked, so little is known about it. This sends small real requests to each line."""
    await slow_down(request, service, "measure", 10, 3600)
    route = await find(service, db.routes, workspace, route_id, "route")
    pairs = await lines_of(service, workspace, route)
    if not pairs:
        raise Problem(409, "This route has no line that can be called.")
    from .replay import ask  # replay needs api.py first

    async def one(target, i):
        team = await service.console_team(workspace["id"], {INTERNAL: [target]})
        text = f"{QUESTIONS[i % 3]} {THINGS[i % len(THINGS)]}."
        try:
            _, _, cost = await ask(service, team, INTERNAL, {"messages": [{"role": "user", "content": text}], "max_tokens": 60})
            return 1, cost
        except service.Refused:
            return 0, 0
    jobs = [(t, i) for i in range(CALLS) for t, _ in pairs]
    results = []
    for start in range(0, len(jobs), 8):
        results += await asyncio.gather(*(one(*job) for job in jobs[start:start + 8]))
    await asyncio.sleep(0.6)  # the request log is written in groups
    await tell(service, workspace, "design", f"{len(jobs)} test calls measured the lines of {route['name']}")
    return {"calls": len(jobs), "answered": sum(ok for ok, _ in results), "cost_usd": sum(c for _, c in results) / 1e6}
