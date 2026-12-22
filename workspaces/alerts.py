"""Messages to Slack, Discord or Google Chat when something needs a person."""
import asyncio
import logging
import os
import time
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import Field
from redis.exceptions import RedisError
from sqlalchemy import delete, func, insert, select, update

from gateway.activity import middle

from . import db, objectives
from .common import Form, Problem, Service, Workspace, find, mine, not_full, same_site, slow_down, tell

log = logging.getLogger("gateway")
CHECK_EVERY_S = float(os.getenv("ALERT_EVERY_S", "30"))
QUIET_S = 1800  # after a message, the same alert stays silent this long
MIN_REQUESTS = 10

# Only these addresses can be used. A free choice would let someone aim the server at a private network.
SERVICES = {"slack": ("https://hooks.slack.com/services/", "text"),
            "discord": ("https://discord.com/api/webhooks/", "content"),
            "google": ("https://chat.googleapis.com/v1/spaces/", "text")}
if test := os.getenv("ALERT_TEST_URL"):  # for the tests, never set on a public server
    SERVICES["test"] = (test, "text")

router = APIRouter(prefix="/api/alerts", dependencies=[Depends(same_site)])


class NewAlert(Form):
    rule: Literal["line_closed", "failing", "slow", "budget", "burn"]
    value: float = Field(0, ge=0, le=100000)
    service: Literal[tuple(SERVICES)]
    url: str = Field(max_length=500)


def show(a):
    return {k: a[k] for k in ("id", "rule", "value", "service", "sent_at", "problem")}


@router.get("")
async def list_alerts(workspace: Workspace, service: Service):
    return [show(a) for a in await service.rows(select(db.alerts).where(mine(db.alerts, workspace)).order_by(db.alerts.c.created_at))]


@router.post("")
async def add_alert(body: NewAlert, request: Request, workspace: Workspace, service: Service):
    await slow_down(request, service, "alert", 20, 3600)
    await not_full(service, db.alerts, workspace, 10)
    start, url = SERVICES[body.service][0], body.url.strip()
    if not url.startswith(start) or ".." in url or "\\" in url or urlsplit(url).hostname != urlsplit(start).hostname:
        raise Problem(400, f"The address must start with {start}")
    # A wrong address should be found now, not on the night of the first outage.
    if problem := await send(request.app.state.client, body.service, url, f"Alerts from {workspace['name']} will arrive here."):
        raise Problem(400, f"The test message did not arrive: {problem}")
    row = {"id": db.new_id(), "workspace_id": workspace["id"], "rule": body.rule, "value": body.value, "service": body.service,
           "sealed_url": service.safe.seal(url, workspace["id"]), "sent_at": None, "problem": None}
    await service.write(insert(db.alerts).values(**row))
    await tell(service, workspace, "alert", f"Alert to {body.service} added")
    return show(row)


@router.delete("/{alert_id}")
async def remove_alert(alert_id: str, workspace: Workspace, service: Service):
    a = await find(service, db.alerts, workspace, alert_id, "alert")
    await service.write(delete(db.alerts).where(mine(db.alerts, workspace, alert_id)))
    await tell(service, workspace, "alert", f"Alert to {a['service']} removed")
    return {"ok": True}


async def send(client, kind, url, text):
    """Returns what went wrong, or None."""
    try:
        r = await client.post(url, json={SERVICES[kind][1]: text}, timeout=8, follow_redirects=False)
    except httpx.HTTPError:
        return "no connection"
    return None if r.status_code < 300 else f"status {r.status_code}"


async def reason_to_send(service, a):
    """The message, or None if all is well."""
    r, mine_ = db.requests.c, a["workspace_id"]
    if a["rule"] == "line_closed":
        e = db.events.c
        since = max(a["sent_at"] or 0, a["created_at"])
        row = await service.one(select(e.text).where((e.workspace_id == mine_) & (e.kind == "line_closed") & (e.created_at > since))
                                .order_by(e.created_at.desc()).limit(1))
        return row and f"{row['text']}. The other lines are answering."
    if a["rule"] == "budget":
        month = service.month_start_ms()
        if a["sent_at"] and a["sent_at"] * 1000 >= month:
            return None  # once a month is enough
        k = db.keys.c
        spent = func.sum(r.cost)
        rows = await service.rows(select(k.name, k.budget_usd, spent.label("spent")).join(db.requests, r.key_id == k.id)
                                  .where((k.workspace_id == mine_) & k.revoked_at.is_(None) & (r.at_ms >= month)).group_by(k.id, k.name, k.budget_usd))
        for row in rows:
            share = 100 * int(row["spent"]) / 1e6 / row["budget_usd"]
            if share >= a["value"]:
                return f"The key {row['name']} has used {share:.0f}% of its budget of ${row['budget_usd']:g} this month."
        return None
    if a["rule"] == "burn":
        for route in await service.rows(select(db.routes).where(db.routes.c.workspace_id == mine_)):
            if route["objective"] and (alarm := (h := await objectives.health(service, mine_, route))["alarm"]):
                speed, left = h["speed"]["1h" if alarm == "fast" else "6h"], max(0, 1 - h["used"])
                return f"{route['name']} uses its error budget {speed:.0f} times too fast. {left:.0%} is left for {route['objective']['days']} days."
        return None
    rows = await service.rows(select(r.status, r.ms).where((r.workspace_id == mine_) & (r.at_ms > (time.time() - 300) * 1000)).limit(5000))
    if len(rows) < MIN_REQUESTS:
        return None
    if a["rule"] == "failing":
        share = 100 * sum(x["status"] in ("all_failed", "broke_mid_stream", "broken_output", "overloaded") for x in rows) / len(rows)
        return f"{share:.0f}% of {len(rows)} requests failed in the last 5 minutes." if share >= a["value"] else None
    slow = middle([x["ms"] for x in rows if x["status"] == "ok"], .95)
    return f"The slowest 5% of requests took {slow} ms or more in the last 5 minutes." if slow and slow >= a["value"] else None


async def check_all(service, client):
    for a in await service.rows(select(db.alerts)):
        quiet = 0 if a["rule"] == "line_closed" else QUIET_S
        if a["sent_at"] and a["sent_at"] > db.now() - quiet:
            continue
        if not (text := await reason_to_send(service, a)):
            continue
        name = (await service.one(select(db.workspaces.c.name).where(db.workspaces.c.id == a["workspace_id"])))["name"]
        url = service.safe.open(a["sealed_url"], a["workspace_id"])
        problem = await send(client, a["service"], url, f"{name}: {text}") if url else "the address can no longer be read, add the alert again"
        await service.write(update(db.alerts).where(db.alerts.c.id == a["id"]).values(sent_at=db.now(), problem=problem))


async def watch(service, client):
    while True:
        await asyncio.sleep(CHECK_EVERY_S)
        try:
            # One gateway copy checks in each round. The others see that the turn is taken.
            if await service.store.r.set("alerts:turn", 1, nx=True, px=int(CHECK_EVERY_S * 900)):
                await check_all(service, client)
        except RedisError:
            log.warning("alerts were not checked: Redis is not reachable")
        except Exception:
            log.exception("checking alerts failed")
