"""Two-step sign-in: after the password or Google, a six-digit code from an app on the phone (TOTP, RFC 6238).

Whoever passes the first step gets no session yet, only a ticket that works for five minutes in the same browser.
"""
import base64
import hmac
import json
import secrets as random
import time
from typing import Annotated
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Request, Response
from pydantic import StringConstraints
from sqlalchemy import delete, func, insert, select, update

from . import db, secrets
from .common import COOKIE, Form, Problem, Service, Workspace, same_site, slow_down

TICKET = "second_step"
TICKET_S = 300
STEP_S = 30
TRIES = 5           # for one ticket
TRIES_AN_HOUR = 20  # for one person, over all tickets, addresses and browsers
CODES = 10

router = APIRouter(prefix="/api", dependencies=[Depends(same_site)])


class Code(Form):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=20)]


def code_at(secret, step):
    digest = hmac.digest(base64.b32decode(secret), step.to_bytes(8, "big"), "sha1")
    start = digest[-1] & 15
    return f"{(int.from_bytes(digest[start:start + 4], 'big') & 0x7fffffff) % 1_000_000:06}"


def matching_step(secret, code):
    """The clock of a phone may be half a minute wrong, so the code before and after are good too."""
    now = int(time.time()) // STEP_S
    return next((s for s in (now, now - 1, now + 1) if hmac.compare_digest(code_at(secret, s).encode(), code.encode())), None)


def spare_code():
    text = base64.b32encode(random.token_bytes(8)).decode().rstrip("=").lower()
    return f"{text[:6]}-{text[6:12]}"


async def factor_of(service, person_id):
    f = db.second_factors.c
    return await service.one(select(db.second_factors).where((f.person_id == person_id) & f.confirmed_at.is_not(None)))


async def accept_code(service, factor, code):
    """True for a good code. Each one works once, also if two requests bring it at the same moment."""
    redis, tries = service.store.r, f"tries:second:{factor['person_id']}"
    if await redis.incr(tries) == 1:
        await redis.expire(tries, 3600)
    if int(await redis.get(tries) or 0) > TRIES_AN_HOUR:
        raise Problem(429, "Too many wrong codes. Wait an hour and try again.")
    f, r = db.second_factors.c, db.recovery_codes.c
    code = code.replace(" ", "").lower()
    if code.isascii() and code.isdigit():
        secret = service.safe.open(factor["sealed_secret"], factor["person_id"])
        step = secret and matching_step(secret, code)
        used, = await service.write(update(db.second_factors).where((f.id == factor["id"]) & (f.last_step < step)).values(last_step=step)) if step else (0,)
    else:
        used, = await service.write(update(db.recovery_codes).where(
            (r.person_id == factor["person_id"]) & (r.code_hash == secrets.fingerprint(code)) & r.used_at.is_(None)).values(used_at=db.now()))
    if used:
        await redis.delete(tries)
    return bool(used)


# ---- signing in
async def needed(request, response, service, person_id, **plan):
    """Called after the first step. If the person uses codes, this hands out a ticket, and `plan` is what to do later."""
    if not await factor_of(service, person_id):
        return False
    ticket = secrets.token()
    await service.store.r.set(f"second:{secrets.fingerprint(ticket)}", json.dumps({"person": person_id, **plan}), ex=TICKET_S)
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(TICKET, ticket, max_age=TICKET_S, httponly=True, secure=secure, samesite="lax", path="/api/second")
    return True


async def redeem(request, response, service, code):
    """Swaps the ticket and a good code for the plan."""
    await slow_down(request, service, "second", 30, 900)
    redis, key = service.store.r, f"second:{secrets.fingerprint(request.cookies.get(TICKET, ''))}"
    raw = await redis.get(key)
    if not raw:
        raise Problem(410, "This took too long. Please sign in again.")
    plan = json.loads(raw)
    if await redis.incr(f"{key}:tries") > TRIES:
        await redis.delete(key)
        raise Problem(410, "Too many wrong codes. Please sign in again.")
    await redis.expire(f"{key}:tries", TICKET_S)
    factor = await factor_of(service, plan["person"])
    if factor and not await accept_code(service, factor, code):
        raise Problem(401, "This code is wrong or was already used. Wait for the next one.")
    if not await redis.getdel(key):  # the same ticket in two tabs
        raise Problem(410, "This took too long. Please sign in again.")
    response.delete_cookie(TICKET, path="/api/second")
    return plan


# ---- the account page
def own(workspace):
    if not workspace["person_id"]:
        raise Problem(409, "Create an account first.")
    return workspace["person_id"]


@router.get("/account/second")
async def show(workspace: Workspace, service: Service):
    person, r = own(workspace), db.recovery_codes.c
    left = await service.one(select(func.count().label("n")).where((r.person_id == person) & r.used_at.is_(None)))
    return {"on": bool(await factor_of(service, person)), "spare_codes": left["n"]}


@router.post("/account/second/start")
async def start(request: Request, workspace: Workspace, service: Service):
    person, f = own(workspace), db.second_factors.c
    await slow_down(request, service, "second-start", 20, 3600)
    if await factor_of(service, person):
        raise Problem(409, "Two-step sign-in is already on.")
    secret = base64.b32encode(random.token_bytes(20)).decode()
    await service.write(
        delete(db.second_factors).where((f.person_id == person) & f.confirmed_at.is_(None)),
        insert(db.second_factors).values(person_id=person, sealed_secret=service.safe.seal(secret, person), last_step=0))
    label = quote(f"LLM Gateway:{workspace['who']}")
    return {"secret": secret, "address": f"otpauth://totp/{label}?" + urlencode({"secret": secret, "issuer": "LLM Gateway"}, quote_via=quote)}


@router.post("/account/second/confirm")
async def confirm(body: Code, request: Request, workspace: Workspace, service: Service):
    """Only a first good code switches it on, so nobody is locked out by a code that was never scanned."""
    person, f, s = own(workspace), db.second_factors.c, db.sessions.c
    waiting = await service.one(select(db.second_factors).where((f.person_id == person) & f.confirmed_at.is_(None)))
    if not waiting:
        raise Problem(409, "Start again to get a new code to scan.")
    if not await accept_code(service, waiting, body.code):
        raise Problem(400, "This code is wrong. Check that the clock of your phone is right, and use the newest code.")
    codes = [spare_code() for _ in range(CODES)]
    await service.write(
        update(db.second_factors).where(f.id == waiting["id"]).values(confirmed_at=db.now()),
        delete(db.recovery_codes).where(db.recovery_codes.c.person_id == person),
        insert(db.recovery_codes).values([{"id": db.new_id(), "created_at": db.now(), "person_id": person, "code_hash": secrets.fingerprint(c)} for c in codes]),
        # Whoever is signed in somewhere else came in with one step.
        delete(db.sessions).where((s.person_id == person) & (s.token_hash != secrets.fingerprint(request.cookies[COOKIE]))))
    return {"codes": codes}  # shown once


@router.post("/account/second/off")
async def switch_off(body: Code, workspace: Workspace, service: Service):
    person = own(workspace)
    factor = await factor_of(service, person)
    if not factor:
        raise Problem(409, "Two-step sign-in is not on.")
    if not await accept_code(service, factor, body.code):
        raise Problem(400, "This code is wrong or was already used. Wait for the next one.")
    await service.write(delete(db.second_factors).where(db.second_factors.c.person_id == person),
                        delete(db.recovery_codes).where(db.recovery_codes.c.person_id == person))
    return {"ok": True}
