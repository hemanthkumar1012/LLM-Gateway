"""E-mails to the host of the site: somebody made an account, signed in, or asks for the Business plan.

They go out through the web address of Resend, because free servers often may not use the ports for mail.
Without RESEND_API_KEY nothing is sent. The mails are plain text, so a name in them can do no harm.
"""
import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends
from redis.exceptions import RedisError
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError

from . import db
from .common import Form, Problem, Service, same_site
from .host import host_only, is_host

log = logging.getLogger("gateway")
SEND_URL = os.getenv("RESEND_URL", "https://api.resend.com/emails")
A_DAY = 90          # the free plan of Resend allows 100, and the test button needs a few
NEW_S = 600         # the first sign-in this soon after the account was made belongs to it
QUIET_S = 600       # signing in again this soon is no news
DEFAULTS = {"accounts": True, "logins": True, "plans": True}

router = APIRouter(prefix="/api/host/mail", dependencies=[Depends(same_site), Depends(host_only)])


def recipient():
    return next((e.strip() for e in os.getenv("HOST_EMAILS", "").split(",") if "@" in e), "")


def ready():
    return bool(os.getenv("RESEND_API_KEY") and recipient())


def site():
    return os.getenv("PUBLIC_URL", "").split(",")[0].strip()


async def wishes(service):
    row = await service.one(select(db.settings.c.value).where(db.settings.c.name == "host mail"))
    return {**DEFAULTS, **(row["value"] if row else {})}


async def send(client, subject, lines):
    """Returns what went wrong, or an empty text."""
    try:
        r = await client.post(SEND_URL, timeout=10, headers={"authorization": f"Bearer {os.getenv('RESEND_API_KEY', '')}"}, json={
            "from": os.getenv("MAIL_FROM", "LLM Gateway <onboarding@resend.dev>"), "to": [recipient()],
            "subject": " ".join(subject.split())[:150], "text": "\n".join(lines)})
    except httpx.HTTPError as e:
        return f"The mail service could not be reached ({type(e).__name__})."
    if r.status_code < 300:
        return ""
    try:
        said = str(r.json().get("message", ""))[:300]
    except ValueError:
        said = ""
    return f"The mail service refused it: {said or r.status_code}"


async def first_time(service, key, seconds):
    return bool(await service.store.r.set(f"mail:{key}", 1, nx=True, ex=seconds))


async def deliver(service, subject, lines):
    """At most A_DAY mails a day. The last one says that it is the last."""
    day = f"mail:day:{time.strftime('%Y-%m-%d', time.gmtime())}"
    count = await service.store.r.incr(day)
    if count == 1:
        await service.store.r.expire(day, 2 * 86400)
    if count > A_DAY:
        return
    if count == A_DAY:
        lines = [*lines, "", "This was the last mail for today, because the free mail service has a daily limit. Your host page shows the rest."]
    if problem := await send(service.client, subject, lines):
        log.warning("no mail to the host: %s", problem)


def now_in_india():
    return datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")


async def who_is(service, person_id):
    p, pr, g = db.people.c, db.profiles.c, db.google_accounts.c
    return await service.one(select(p.id, p.email, p.created_at, pr.details, g.email.label("google")).select_from(
        db.people.outerjoin(db.profiles, pr.person_id == p.id).outerjoin(db.google_accounts, g.person_id == p.id)).where(p.id == person_id))


async def signed_in(service, person_id):
    if not ready():
        return
    person = await who_is(service, person_id)
    if not person or is_host(person["google"]):
        return
    wanted, name = await wishes(service), (person["details"] or {}).get("name") or person["email"].split("@")[0]
    try:
        new = person["created_at"] > db.now() - NEW_S and await first_time(service, f"new:{person_id}", 2 * NEW_S)
        fresh = await first_time(service, f"in:{person_id}", QUIET_S)
        if not (wanted["accounts"] if new else wanted["logins"] and fresh):
            return
        total = await service.one(select(func.count().label("n")).select_from(db.people))
        await deliver(service, f"New account: {name}" if new else f"Signed in: {name}", [
            f"{name} {'made an account on' if new else 'signed in to'} LLM Gateway.", "",
            f"E-mail: {person['email']}{'' if person['google'] else ' (typed in, not confirmed)'}", f"Time: {now_in_india()}",
            f"Accounts in all: {total['n']}", "", f"See this person: {site()}/host/{person_id}"])
    except RedisError:
        log.warning("no mail to the host, redis is away")


async def wants_business(service, workspace):
    if not ready() or not (await wishes(service))["plans"]:
        return
    try:
        await deliver(service, f"Wants Business: {workspace['name']}", [
            f"{workspace['who']} asks for the Business plan for {workspace['name']}.", "", f"Time: {now_in_india()}", "",
            f"Open the company: {site()}/host/company/{workspace['id']}"])
    except RedisError:
        log.warning("no mail to the host, redis is away")


# ---- the host page
@router.get("")
async def show(service: Service):
    return {"ready": ready(), "to": recipient(), **await wishes(service)}


class Wishes(Form):
    accounts: bool
    logins: bool
    plans: bool


@router.put("")
async def save(body: Wishes, service: Service):
    s = db.settings.c
    there = update(db.settings).where(s.name == "host mail").values(value=body.model_dump())
    changed, = await service.write(there)
    if not changed:
        try:
            await service.write(insert(db.settings).values(name="host mail", value=body.model_dump()))
        except IntegrityError:  # two tabs at the same moment
            await service.write(there)
    return await show(service)


@router.post("/test")
async def test(service: Service):
    if not ready():
        raise Problem(409, "The key of the mail service is not set on the server yet.")
    if not await first_time(service, "test", 10):
        raise Problem(429, "Wait ten seconds before the next test.")
    if problem := await send(service.client, "Test from LLM Gateway", ["This works. You will get a mail here when somebody makes an account or signs in.", "", f"Time: {now_in_india()}"]):
        raise Problem(502, problem)
    return {"to": recipient()}
