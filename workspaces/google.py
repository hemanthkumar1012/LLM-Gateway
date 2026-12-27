"""Sign in with Google (OpenID Connect, authorization code with PKCE).

It is off until GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are set. The account number, the e-mail address
and "is it confirmed" are read, and once also the name and the photo. No Google token is stored.
"""
import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Literal
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from . import db, profile, second, secrets
from .common import COOKIE, Form, Problem, Service, current, same_site, sign_in, slow_down
from .people import accept, open_invite
from .people import enter as enter_first

log = logging.getLogger("gateway")
AUTH_URL = os.getenv("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
TOKEN_URL = os.getenv("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
TRIP = "google_trip"  # ties the way back to the browser that started
TRIP_S = 600

router = APIRouter(prefix="/api/google", dependencies=[Depends(same_site)])


class Refused(Exception):
    """The reason is one of the words that the console knows, see web/src/console/google.js."""


def client():
    return os.getenv("GOOGLE_CLIENT_ID", "").strip(), os.getenv("GOOGLE_CLIENT_SECRET", "").strip()


def addresses():
    """Where the console is reachable. A list written by hand, because headers can be invented by a caller."""
    return [a.strip().rstrip("/") for a in os.getenv("PUBLIC_URL", "").split(",") if a.strip()]


@router.get("")
async def available():
    return {"google": bool(all(client()) and addresses())}


class Start(Form):
    purpose: Literal["enter", "keep", "join"]
    invitation: str = Field(default="", max_length=100)


@router.post("/start")
async def start(body: Start, request: Request, response: Response, service: Service):
    if not (all(client()) and addresses()):
        raise Problem(404, "Signing in with Google is not set up on this server.")
    home = request.headers.get("origin", "")
    if home not in addresses():
        raise Problem(409, f"Open {addresses()[0]}/console to use Google.")
    await slow_down(request, service, "google", 20, 900)
    trip = {"purpose": body.purpose, "home": home, "verifier": secrets.token(), "nonce": secrets.token()}
    if body.purpose == "keep":
        workspace = await current(request, service)
        trip["place"] = "/console/account" if workspace["person_id"] else "/console/settings"
        trip |= {"workspace": workspace["id"], "session": secrets.fingerprint(request.cookies[COOKIE])}
    if body.purpose == "join":
        await open_invite(service, secrets.fingerprint(body.invitation))
        trip["invitation"] = secrets.fingerprint(body.invitation)
    state, browser = secrets.token(), secrets.token()
    trip["browser"] = secrets.fingerprint(browser)
    await service.store.r.set(f"google:{secrets.fingerprint(state)}", json.dumps(trip), ex=TRIP_S)
    response.set_cookie(TRIP, browser, max_age=TRIP_S, httponly=True, secure=home.startswith("https:"), samesite="lax", path="/api/google")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(trip["verifier"].encode()).digest()).rstrip(b"=").decode()
    return {"url": AUTH_URL + "?" + urlencode({
        "client_id": client()[0], "redirect_uri": home + "/api/google/callback", "response_type": "code", "scope": "openid email profile",
        "state": state, "nonce": trip["nonce"], "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})}


@router.get("/callback")
async def callback(request: Request, service: Service, state: str = "", code: str = "", error: str = ""):
    raw = await service.store.r.getdel(f"google:{secrets.fingerprint(state)}")  # works once
    trip = json.loads(raw) if raw else None
    if not trip or not hmac.compare_digest(trip["browser"], secrets.fingerprint(request.cookies.get(TRIP, ""))):
        return go_home(addresses()[0] if addresses() else "", "/console", "expired")
    place = trip.get("place", "/console")
    try:
        if error or not code:
            raise Refused("cancelled")
        google = await ask_google(service, trip, code)
        response = go_home(trip["home"], place, "connected" if trip["purpose"] == "keep" else "")
        if await {"enter": enter, "keep": keep, "join": join}[trip["purpose"]](request, response, service, trip, google):
            response.headers["location"] = f"{trip['home']}/console#google=second"  # the console asks for the code
        return response
    except Refused as e:
        return go_home(trip["home"], place, str(e))
    except Problem:  # paused by the owner or the host
        return go_home(trip["home"], place, "paused")


def go_home(home, place, word):
    response = RedirectResponse(f"{home}{place}{'#google=' + word if word else ''}", 303, headers={"cache-control": "no-store"})
    response.delete_cookie(TRIP, path="/api/google")
    return response


async def ask_google(service, trip, code):
    """Swaps the code for the ID token. It comes straight from Google over TLS, so OpenID Connect
    (3.1.3.7) allows to rely on that instead of checking its signature. All other claims are checked."""
    id_, secret = client()
    try:
        r = await service.client.post(TOKEN_URL, timeout=10, data={
            "client_id": id_, "client_secret": secret, "code": code, "code_verifier": trip["verifier"],
            "grant_type": "authorization_code", "redirect_uri": trip["home"] + "/api/google/callback"})
        if r.status_code != 200:
            log.warning("google refused the code: %s", r.status_code)
            raise Refused("failed")
        part = r.json()["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        good = (claims["iss"] in ISSUERS and claims["aud"] == id_ and claims["exp"] > time.time()
                and hmac.compare_digest(claims["nonce"], trip["nonce"]))
        subject, email = str(claims["sub"]), claims["email"].strip().lower()
    except (httpx.HTTPError, KeyError, IndexError, AttributeError, TypeError, ValueError, binascii.Error) as e:
        log.warning("no usable answer from google: %s", type(e).__name__)
        raise Refused("failed") from None
    if not good:
        raise Refused("failed")
    if claims.get("email_verified") is not True:
        raise Refused("unconfirmed")
    return {"subject": subject, "email": email, "name": str(claims.get("name") or ""), "picture": str(claims.get("picture") or "")}


async def fetch_photo(client_, address):
    """Only from Google's own photo server, and only if it is a small photo."""
    parts = urlsplit(address)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".googleusercontent.com"):
        return None
    try:
        r = await client_.get(address, timeout=4, follow_redirects=False)
    except (httpx.HTTPError, httpx.InvalidURL):
        return None
    good = r.status_code == 200 and len(r.content) <= profile.PHOTO_BYTES and profile.kind_of(r.content)
    return r.content if good else None


async def introduce(service, person, google):
    """Fills in the name and the photo once. Later the account page decides, also if somebody removed them there."""
    p = db.profiles.c
    if await service.one(select(p.id).where(p.person_id == person["id"])):
        return
    photo = await fetch_photo(service.client, google["picture"])
    details = profile.Profile(name=google["name"].strip()[:60]).model_dump()
    try:
        await service.write(insert(db.profiles).values(person_id=person["id"], details=details, photo=photo, photo_at=db.now() if photo else None))
    except IntegrityError:  # two tabs at the same moment
        pass


async def owner_of(service, google):
    g, p = db.google_accounts.c, db.people.c
    found = await service.one(select(p.id, p.email, g.email.label("proven")).join(db.google_accounts, g.person_id == p.id).where(g.subject == google["subject"]))
    if found and found.pop("proven") != google["email"]:
        await service.write(update(db.google_accounts).where(g.subject == google["subject"]).values(email=google["email"]))
    return found


async def person_for(service, google):
    if person := await owner_of(service, google):
        return person
    # Password accounts never proved that the address is theirs. If one with this address were joined to
    # Google here, whoever registered it first would keep his password and share the account from now on.
    if await service.one(select(db.people.c.id).where(db.people.c.email == google["email"])):
        raise Refused("password")
    person = {"id": db.new_id(), "email": google["email"]}
    try:
        await service.write(
            insert(db.people).values(**person, password=secrets.hash_password(secrets.token())),  # nobody knows this one
            insert(db.google_accounts).values(person_id=person["id"], subject=google["subject"], email=google["email"]))
    except IntegrityError:  # two tabs at the same moment
        person = await owner_of(service, google)
        if not person:
            raise Refused("password") from None
    return person


# These three return True if a code from the phone is still needed.
async def enter(request, response, service, trip, google):
    person = await person_for(service, google)
    if await second.needed(request, response, service, person["id"], then="enter"):
        return True
    await introduce(service, person, google)
    await enter_first(request, response, service, person)


async def join(request, response, service, trip, google):
    try:
        invitation = await open_invite(service, trip["invitation"])
        person = await person_for(service, google)
        if await second.needed(request, response, service, person["id"], then="join", invitation=trip["invitation"]):
            return True
        await introduce(service, person, google)
        await accept(service, invitation, person)
    except Problem:
        raise Refused("invitation") from None
    await sign_in(request, response, service, invitation["workspace_id"], person["id"])


async def keep(request, response, service, trip, google):
    """A guest gets an account for the workspace; somebody with an account can use Google from now on."""
    s = db.sessions.c
    session = await service.one(select(db.sessions).where(
        (s.token_hash == secrets.fingerprint(request.cookies.get(COOKIE, ""))) & (s.expires_at > db.now())))
    if not session or session["token_hash"] != trip["session"] or session["workspace_id"] != trip["workspace"]:
        raise Refused("expired")
    if session["person_id"]:
        owner = await owner_of(service, google)
        if owner and owner["id"] != session["person_id"]:
            raise Refused("taken")
        if not owner:
            try:
                await service.write(insert(db.google_accounts).values(person_id=session["person_id"], subject=google["subject"], email=google["email"]))
            except IntegrityError:  # another Google account is connected already
                raise Refused("other") from None
        await introduce(service, {"id": session["person_id"]}, google)
        return
    person = await person_for(service, google)
    if await second.needed(request, response, service, person["id"], then="keep", workspace=trip["workspace"], session=trip["session"]):
        return True
    await introduce(service, person, google)
    try:
        await service.write(
            insert(db.members).values(workspace_id=trip["workspace"], person_id=person["id"], role="owner"),
            update(db.sessions).where(s.token_hash == trip["session"]).values(person_id=person["id"]))
    except IntegrityError:
        raise Refused("failed") from None
