"""What all parts of the console's API share: who is asking, what they may do, and small helpers."""
from typing import Annotated

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import func, insert, or_, select, update

from . import db, secrets

COOKIE = "workspace"
SESSION_S = 30 * 86400
SEEN_S = 600
INTERNAL = "(console)"  # replays and tests in the request log; no real route can have this name

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=200,
                                         pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]

# Permissions live in one place, and what is not listed is refused for viewers. A new endpoint is safe by default.
VIEWERS_MAY = {"/api/logout", "/api/switch", "/api/join", "/api/google/start", "/api/account", "/api/account/profile", "/api/account/photo",
               "/api/account/second/start", "/api/account/second/confirm", "/api/account/second/off", "/api/mine/key"}
# A user of a company asks questions and sees his own use, nothing else.
USERS_MAY = VIEWERS_MAY | {"/api/me", "/api/mine", "/api/mine/key", "/api/routes", "/api/playground", "/api/feedback", "/api/account/second"}
OWNERS_ONLY = ("/api/members", "/api/invites", "/api/workspace", "/api/settings", "/api/providers", "/api/alerts")


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


async def show_problem(_, e: Problem):
    return JSONResponse({"error": {"message": e.message}}, e.status)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


async def same_site(request: Request):
    """The cookie is SameSite=Lax. This header is a second lock: another website cannot send it."""
    if request.method != "GET" and request.headers.get("x-console") != "1":
        raise Problem(403, "This request did not come from the console.")


def service_of(request: Request):
    return request.app.state.service


async def current(request: Request, service=Depends(service_of)):
    """The workspace of this browser, with the person and the role in it."""
    token = request.cookies.get(COOKIE, "")
    s, m = db.sessions.c, db.members.c
    row = token and await service.one(
        select(db.workspaces, s.person_id, db.people.c.email.label("who"), db.people.c.seen_at.label("person_seen_at"),
               m.role, or_(m.paused_at.is_not(None), db.people.c.paused_at.is_not(None)).label("person_paused"))
        .select_from(db.sessions.join(db.workspaces, s.workspace_id == db.workspaces.c.id)
                     .outerjoin(db.people, db.people.c.id == s.person_id)
                     .outerjoin(db.members, (m.workspace_id == s.workspace_id) & (m.person_id == s.person_id)))
        .where((s.token_hash == secrets.fingerprint(token)) & (s.expires_at > db.now())))
    if not row:
        raise Problem(401, "Open a workspace first.")
    if not row["person_id"]:  # no account yet: whoever has the cookie owns the workspace
        row.update(role="owner", who="Guest")
    if not row["role"]:
        raise Problem(401, "You are no longer a member of this workspace.")
    if row["paused_at"] or (row["person_id"] and row["person_paused"]):
        raise Problem(401, "Your access is paused. Ask the owner of your company.")
    if row["person_id"] and (row["person_seen_at"] or 0) < db.now() - SEEN_S:
        service.later(service.write(update(db.people).where(db.people.c.id == row["person_id"]).values(seen_at=db.now())))
    path = request.url.path
    if row["role"] == "user" and (path not in USERS_MAY or (path == "/api/routes" and request.method != "GET")) and not path.startswith("/api/host"):
        raise Problem(403, "This part is for the people who run your company's gateway.")
    if request.method != "GET" and not path.startswith("/api/host/"):  # those ask for the host, whatever the role here
        if row["role"] == "viewer" and path not in VIEWERS_MAY:
            raise Problem(403, "Viewers can look but not change anything. Ask an owner for the editor role.")
        if row["role"] != "owner" and path.startswith(OWNERS_ONLY):
            raise Problem(403, "Only an owner can do this.")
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


async def sign_in(request, response, service, workspace_id, person_id=None):
    token = secrets.token()
    await service.write(insert(db.sessions).values(
        workspace_id=workspace_id, person_id=person_id, token_hash=secrets.fingerprint(token), expires_at=db.now() + SESSION_S))
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, token, max_age=SESSION_S, httponly=True, secure=secure, samesite="lax", path="/api")
    if person_id:
        service.later(service.signed_in(person_id))  # nobody waits for the mail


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


async def tell(service, workspace, kind, text):
    """One line in the activity log, with the person who did it."""
    await service.add_event(workspace["id"], kind, text, workspace["who"])
