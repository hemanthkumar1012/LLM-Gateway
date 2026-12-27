"""Workspaces, accounts, members and invitations.

A visitor gets a workspace with one click. An account keeps it, and an account can belong to several
workspaces, with one role in each: owners decide, editors work, viewers look.
"""
import os
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from . import catalog, db, host, profile, second, secrets
from .common import COOKIE, Email, Form, Name, Problem, Service, Workspace, find, mine, not_full, same_site, sign_in, slow_down, tell

INVITE_S = 7 * 86400
Role = Literal["owner", "editor", "viewer"]

router = APIRouter(prefix="/api", dependencies=[Depends(same_site)])


async def create_workspace(service, name="My workspace", person_id=None, recruiter=False):
    id_ = db.new_id()
    simulated = {slot: db.new_id() for slot in catalog.SIMULATED}
    queries = [
        insert(db.workspaces).values(id=id_, name=name, keep_text=False, recruiter=recruiter),
        insert(db.providers).values([
            {"id": p, "workspace_id": id_, "name": catalog.SIMULATED[slot][0], "kind": slot,
             "created_at": db.now(), "sealed_key": None, "key_hint": None} for slot, p in simulated.items()]),
        insert(db.routes).values(
            workspace_id=id_, name="main", hedge=True, cache=False, learn=False,
            targets=[{"provider_id": simulated[slot], "model": model, "input_per_m": low, "output_per_m": high}
                     for slot, (_, model, low, high) in catalog.SIMULATED.items()]),
        # The console runs on its own key. Nobody knows this key, so it cannot be used from outside.
        insert(db.keys).values(workspace_id=id_, name="Playground", hint="", internal=True,
                               key_hash=secrets.fingerprint(secrets.token()), rpm=600, budget_usd=20.0),
        insert(db.events).values(workspace_id=id_, kind="created", text="Workspace opened", who="Recruiter" if recruiter else "Guest")]
    if person_id:
        queries.append(insert(db.members).values(workspace_id=id_, person_id=person_id, role="owner"))
    await service.write(*queries)
    return id_


async def workspaces_of(service, person_id):
    m, w = db.members.c, db.workspaces.c
    return await service.rows(select(w.id, w.name, m.role).select_from(
        db.members.join(db.workspaces, w.id == m.workspace_id)).where(m.person_id == person_id).order_by(m.created_at, w.name, w.id))


async def describe(service, workspace):
    person = workspace["person_id"]
    known = await profile.look_up(service, person) if person else {"name": "", "photo": None}
    google = person and await service.one(select(db.google_accounts.c.email).where(db.google_accounts.c.person_id == person))
    return {"id": workspace["id"], "person": {"name": known["name"], "photo": known["photo"]}, "name": workspace["name"], "keep_text": workspace["keep_text"], "role": workspace["role"],
            "email": workspace["who"] if person else None, "temporary": service.temporary, "recruiter": bool(not person and workspace.get("recruiter")),
            "second_step": bool(person and await second.factor_of(service, person)),
            "google": bool(google), "host": bool(google) and host.is_host(google["email"]),
            "workspaces": await workspaces_of(service, person) if person else []}


async def as_member(service, workspace_id, person):
    """Describes a workspace right after signing in, when the cookie is not in the request yet."""
    row = await service.one(select(db.workspaces, db.members.c.role).join(
        db.members, db.members.c.workspace_id == db.workspaces.c.id)
        .where((db.workspaces.c.id == workspace_id) & (db.members.c.person_id == person["id"])))
    return await describe(service, {**row, "person_id": person["id"], "who": person["email"]})


@router.post("/guest")
async def open_guest(request: Request, response: Response, service: Service):
    if os.getenv("GUESTS") == "no":
        raise Problem(403, "Sign in or create an account first.")
    await slow_down(request, service, "guest", 20, 3600)
    id_ = await create_workspace(service)
    await sign_in(request, response, service, id_)
    return await describe(service, {"id": id_, "name": "My workspace", "keep_text": False, "role": "owner", "person_id": None})


@router.post("/recruiter")
async def open_for_a_recruiter(request: Request, response: Response, service: Service):
    """A look around without an account. Everybody gets a workspace of their own, so visitors cannot disturb each other."""
    await slow_down(request, service, "recruiter", 20, 3600)
    id_ = await create_workspace(service, "Recruiter demo", recruiter=True)
    await sign_in(request, response, service, id_)
    return await describe(service, {"id": id_, "name": "Recruiter demo", "keep_text": False, "role": "owner", "person_id": None, "recruiter": True})


# ---- accounts
class Account(Form):
    email: Email
    password: str = Field(min_length=10, max_length=200)


class NewAccount(Account):
    name: profile.line(60) = ""


async def new_person(service, body):
    person = {"id": db.new_id(), "email": body.email, "password": secrets.hash_password(body.password)}
    try:
        await service.write(insert(db.people).values(**person))
    except IntegrityError:
        raise Problem(409, "This e-mail address already has an account. Sign in instead.")
    return person


async def known_person(service, body):
    person = await service.one(select(db.people).where(db.people.c.email == body.email))
    if not secrets.check_password(body.password, person and person["password"]):
        raise Problem(401, "The e-mail address or the password is wrong.")
    return person


@router.post("/account")
async def save_account(body: NewAccount, request: Request, workspace: Workspace, service: Service):
    await slow_down(request, service, "account", 10, 3600)
    if workspace["person_id"]:
        raise Problem(409, "You already have an account.")
    person = await new_person(service, body)
    token = secrets.fingerprint(request.cookies[COOKIE])
    await service.write(
        insert(db.members).values(workspace_id=workspace["id"], person_id=person["id"], role="owner"),
        update(db.sessions).where(db.sessions.c.token_hash == token).values(person_id=person["id"]))
    await introduce(service, person, body)
    return await as_member(service, workspace["id"], person)


async def introduce(service, person, body):
    if body.name:
        await profile.save(service, person["id"], details=profile.Profile(name=body.name).model_dump())


@router.post("/register")
async def register(body: NewAccount, request: Request, response: Response, service: Service):
    """An account and its first workspace, for somebody who has neither."""
    await slow_down(request, service, "account", 10, 3600)
    person = await new_person(service, body)
    await introduce(service, person, body)
    id_ = await create_workspace(service, person_id=person["id"])
    await sign_in(request, response, service, id_, person["id"])
    return await as_member(service, id_, person)


async def erase(service, person_id, by_host=False):
    """Removes the person, and every workspace that nobody else is in."""
    m, alone, heirs = db.members.c, [], []
    for w in await workspaces_of(service, person_id):
        others = await service.rows(select(m.id, m.role).where((m.workspace_id == w["id"]) & (m.person_id != person_id)).order_by(m.created_at, m.id))
        if not others:
            alone.append(w["id"])
        elif w["role"] == "owner" and not any(o["role"] == "owner" for o in others):
            if not by_host:
                raise Problem(409, f"You are the only owner of {w['name']}. Make someone else an owner first.")
            heirs.append(min(others, key=lambda o: o["role"] != "editor")["id"])  # editors before viewers, then who came first
    await service.write(
        *[update(db.members).where(m.id == h).values(role="owner") for h in heirs],
        delete(db.sessions).where(db.sessions.c.person_id == person_id),
        delete(db.workspaces).where(db.workspaces.c.id.in_(alone)),
        delete(db.people).where(db.people.c.id == person_id))  # the memberships and the link to Google go with it
    for id_ in alone:
        await service.forget(id_)


@router.delete("/account")
async def delete_account(workspace: Workspace, response: Response, service: Service):
    if not workspace["person_id"]:
        raise Problem(409, "This workspace has no account. Delete the workspace instead.")
    await erase(service, workspace["person_id"])
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


@router.delete("/host/customers/{person_id}", dependencies=[Depends(host.host_only)])
async def delete_customer(person_id: str, service: Service):
    g = db.google_accounts.c
    google = await service.one(select(g.email).where(g.person_id == person_id))
    if google and host.is_host(google["email"]):
        raise Problem(409, "This is a host. Hosts are not deleted from here.")
    await host.person_of(service, person_id)
    await erase(service, person_id, by_host=True)
    return {"ok": True}


@router.post("/login")
async def login(body: Account, request: Request, response: Response, service: Service):
    await slow_down(request, service, "login", 10, 900)
    person = await known_person(service, body)
    if await second.needed(request, response, service, person["id"], then="enter"):
        return {"second_step": True}
    id_ = await enter(request, response, service, person)
    return await as_member(service, id_, person)


async def enter(request, response, service, person):
    """Signs somebody in to the first workspace of the account."""
    known = await workspaces_of(service, person["id"])
    id_ = known[0]["id"] if known else await create_workspace(service, person_id=person["id"])
    await sign_in(request, response, service, id_, person["id"])
    return id_


@router.post("/second")
async def second_step(body: second.Code, request: Request, response: Response, service: Service):
    """The code from the phone. It ends what the password or Google began: signing in, joining a workspace,
    or keeping what a guest has built."""
    plan = await second.redeem(request, response, service, body.code)
    person = await service.one(select(db.people).where(db.people.c.id == plan["person"]))
    if not person:
        raise Problem(410, "This account does not exist any more.")
    if plan["then"] == "join":
        invitation = await open_invite(service, plan["invitation"])
        await accept(service, invitation, person)
        id_ = invitation["workspace_id"]
        await sign_in(request, response, service, id_, person["id"])
    elif plan["then"] == "keep":
        id_ = plan["workspace"]
        await adopt(service, id_, plan["session"], person)
    else:
        id_ = await enter(request, response, service, person)
    return await as_member(service, id_, person)


async def adopt(service, workspace_id, session, person):
    """A guest's workspace now belongs to an account."""
    s = db.sessions.c
    changed, = await service.write(update(db.sessions).where((s.token_hash == session) & (s.workspace_id == workspace_id) & s.person_id.is_(None)
                                                             & (s.expires_at > db.now())).values(person_id=person["id"]))
    if not changed:
        raise Problem(410, "This took too long. Please sign in again.")
    await service.write(insert(db.members).values(workspace_id=workspace_id, person_id=person["id"], role="owner"))


@router.post("/logout")
async def logout(request: Request, response: Response, service: Service):
    token = request.cookies.get(COOKIE, "")
    await service.write(delete(db.sessions).where(db.sessions.c.token_hash == secrets.fingerprint(token)))
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


@router.get("/me")
async def me(workspace: Workspace, service: Service):
    return await describe(service, workspace)


class Switch(Form):
    id: str = Field(max_length=32)


@router.post("/switch")
async def switch(body: Switch, request: Request, workspace: Workspace, service: Service):
    if not any(w["id"] == body.id for w in await workspaces_of(service, workspace["person_id"])):
        raise Problem(404, "You are not a member of this workspace.")
    await service.write(update(db.sessions).where(db.sessions.c.token_hash == secrets.fingerprint(request.cookies[COOKIE]))
                        .values(workspace_id=body.id))
    return await as_member(service, body.id, {"id": workspace["person_id"], "email": workspace["who"]})


class Settings(Form):
    name: Name
    keep_text: bool


@router.put("/settings")
async def save_settings(body: Settings, workspace: Workspace, service: Service):
    queries = [update(db.workspaces).where(db.workspaces.c.id == workspace["id"]).values(**body.model_dump())]
    if not body.keep_text:  # switching it off also removes what was kept
        queries += [update(db.requests).where(mine(db.requests, workspace)).values(question=None, answer=None, body=None),
                    update(db.replays).where(mine(db.replays, workspace)).values(results=[])]
    await service.write(*queries)
    if body.keep_text != workspace["keep_text"]:
        await tell(service, workspace, "settings", f"Keeping the text of requests was switched {'on' if body.keep_text else 'off'}")
    await service.forget(workspace["id"])
    return await describe(service, {**workspace, **body.model_dump()})


@router.delete("/workspace")
async def delete_workspace(workspace: Workspace, response: Response, service: Service):
    await service.write(delete(db.workspaces).where(db.workspaces.c.id == workspace["id"]))
    await service.forget(workspace["id"])
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


# ---- members
@router.get("/members")
async def list_members(workspace: Workspace, service: Service):
    m, p, i, about = db.members.c, db.people.c, db.invites.c, db.profiles.c
    people = await service.rows(select(m.id, m.role, m.created_at, p.email, (p.id == workspace["person_id"]).label("you"), about.details, about.photo_at.label("photo"))
                                .select_from(db.members.join(db.people, p.id == m.person_id).outerjoin(db.profiles, about.person_id == p.id))
                                .where(m.workspace_id == workspace["id"]).order_by(m.created_at))
    invites = await service.rows(select(i.id, i.role, i.expires_at).where(
        mine(db.invites, workspace) & i.used_at.is_(None) & (i.expires_at > db.now())).order_by(i.created_at.desc()))
    for row in people:
        row["details"] = profile.Profile(**(row["details"] or {})).model_dump()
    return {"members": people, "invites": invites if workspace["role"] == "owner" else []}


class NewRole(Form):
    role: Role


async def keep_an_owner(service, workspace, member):
    owners = await service.one(select(func.count().label("n")).where(mine(db.members, workspace) & (db.members.c.role == "owner")))
    if member["role"] == "owner" and owners["n"] < 2:
        raise Problem(409, "A workspace needs an owner. Make someone else an owner first.")


@router.put("/members/{member_id}")
async def change_role(member_id: str, body: NewRole, workspace: Workspace, service: Service):
    member = await find(service, db.members, workspace, member_id, "member")
    if body.role != "owner":
        await keep_an_owner(service, workspace, member)
    await service.write(update(db.members).where(mine(db.members, workspace, member_id)).values(role=body.role))
    email = (await service.one(select(db.people.c.email).where(db.people.c.id == member["person_id"])))["email"]
    await tell(service, workspace, "members", f"{email} is now {body.role}")
    return {"ok": True}


@router.delete("/members/{member_id}")
async def remove_member(member_id: str, workspace: Workspace, service: Service):
    member = await find(service, db.members, workspace, member_id, "member")
    await keep_an_owner(service, workspace, member)
    email = (await service.one(select(db.people.c.email).where(db.people.c.id == member["person_id"])))["email"]
    await service.write(
        delete(db.members).where(mine(db.members, workspace, member_id)),
        delete(db.sessions).where(mine(db.sessions, workspace) & (db.sessions.c.person_id == member["person_id"])))
    await tell(service, workspace, "members", f"{email} was removed")
    return {"ok": True}


# ---- invitations
@router.post("/invites")
async def invite(body: NewRole, workspace: Workspace, service: Service):
    if not workspace["person_id"]:
        raise Problem(409, "Add an account to this workspace first. Then you can invite others.")
    await not_full(service, db.invites, workspace, 50)
    token = secrets.token()
    await service.write(insert(db.invites).values(workspace_id=workspace["id"], role=body.role,
                                                  token_hash=secrets.fingerprint(token), expires_at=db.now() + INVITE_S))
    await tell(service, workspace, "members", f"An invitation for the role {body.role} was created")
    return {"token": token}  # shown once, like a gateway key


@router.delete("/invites/{invite_id}")
async def cancel_invite(invite_id: str, workspace: Workspace, service: Service):
    await service.write(delete(db.invites).where(mine(db.invites, workspace, invite_id)))
    return {"ok": True}


async def open_invite(service, token_hash):
    i = db.invites.c
    row = await service.one(select(db.invites, db.workspaces.c.name).join(db.workspaces, db.workspaces.c.id == i.workspace_id)
                            .where((i.token_hash == token_hash) & i.used_at.is_(None) & (i.expires_at > db.now())))
    if not row:
        raise Problem(404, "This invitation was already used or is too old. Ask for a new one.")
    return row


class Token(Form):
    token: str = Field(max_length=100)


@router.post("/invitation")
async def look_at_invite(body: Token, request: Request, service: Service):
    await slow_down(request, service, "invite", 30, 3600)
    row = await open_invite(service, secrets.fingerprint(body.token))
    return {"workspace": row["name"], "role": row["role"]}


class Join(Token):
    email: Email
    password: str = Field(min_length=10, max_length=200)
    new: bool  # True creates an account, False signs in


async def accept(service, invitation, person):
    # Only one of two people who open the same link at the same moment may use it.
    used, = await service.write(update(db.invites).where((db.invites.c.id == invitation["id"]) & db.invites.c.used_at.is_(None))
                                .values(used_at=db.now()))
    if not used:
        raise Problem(404, "This invitation was already used. Ask for a new one.")
    try:
        await service.write(insert(db.members).values(workspace_id=invitation["workspace_id"], person_id=person["id"], role=invitation["role"]))
        await service.add_event(invitation["workspace_id"], "members", f"{person['email']} joined as {invitation['role']}", person["email"])
    except IntegrityError:
        pass  # already a member, and an invitation never changes a role


@router.post("/join")
async def join(body: Join, request: Request, response: Response, service: Service):
    await slow_down(request, service, "login", 10, 900)
    invitation = await open_invite(service, secrets.fingerprint(body.token))
    person = await (new_person if body.new else known_person)(service, body)
    if not body.new and await second.needed(request, response, service, person["id"], then="join", invitation=invitation["token_hash"]):
        return {"second_step": True}
    await accept(service, invitation, person)
    await sign_in(request, response, service, invitation["workspace_id"], person["id"])
    return await as_member(service, invitation["workspace_id"], person)
