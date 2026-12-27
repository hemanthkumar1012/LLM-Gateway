"""A workspace is a company. Its owner decides who is in it, what each person may spend and who is paused,
and the host of the site can do the same in every company, choose its plan, pause it or delete it.

Every person has one key of their own in each company. Questions in the console and requests of their own apps
are counted on it, so both share one budget.
"""
import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import case, delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from . import db, notify, profile, secrets
from .common import Form, Problem, Service, Workspace, find, mine, same_site
from .host import host_only, is_host

PLANS = {"free": {"name": "Free", "people": 3}, "business": {"name": "Business", "people": 25}}
# What a new person may do until the owner decides otherwise. Owners and editors also try out routes with test traffic.
FIRST_LIMITS = {"user": {"rpm": 60, "budget_usd": 5.0}, "viewer": {"rpm": 60, "budget_usd": 5.0}}
TEAM_LIMITS = {"rpm": 600, "budget_usd": 20.0}
Role = Literal["owner", "editor", "user", "viewer"]

router = APIRouter(prefix="/api", dependencies=[Depends(same_site)])
hosts = APIRouter(prefix="/api/host/companies", dependencies=[Depends(same_site), Depends(host_only)])


def plan_of(workspace):
    id_ = workspace.get("plan") or "free"
    return {"id": id_, **PLANS[id_]}


# ---- a person's own key
def key_id_of(workspace_id, person_id):
    """Always the same for one person in one company, so two requests at the same moment cannot make two."""
    return hashlib.sha256(f"{workspace_id} {person_id}".encode()).hexdigest()[:32]


async def own_key(service, workspace_id, person_id):
    k, m, p = db.keys.c, db.members.c, db.people.c
    id_ = key_id_of(workspace_id, person_id)
    if row := await service.one(select(db.keys).where(k.id == id_)):
        return row
    who = await service.one(select(m.role, p.email).join(db.people, p.id == m.person_id).where((m.workspace_id == workspace_id) & (m.person_id == person_id)))
    if not who:
        raise Problem(404, "This person is not in the workspace any more.")
    try:
        await service.write(insert(db.keys).values(
            id=id_, workspace_id=workspace_id, person_id=person_id, name=who["email"][:40], hint="", internal=False, mask=True,
            key_hash=secrets.fingerprint(secrets.token()), **FIRST_LIMITS.get(who["role"], TEAM_LIMITS)))  # nobody knows this secret yet
    except IntegrityError:
        pass
    return await service.one(select(db.keys).where(k.id == id_))


async def team_of(service, workspace):
    """Whose limits count for a question in the console."""
    if not workspace["person_id"]:
        return await service.playground_team(workspace["id"])
    id_ = key_id_of(workspace["id"], workspace["person_id"])
    if team := await service.team_by_id(id_):  # usually still in memory
        return team
    await own_key(service, workspace["id"], workspace["person_id"])
    return await service.team_by_id(id_)


def person_of_key(key):
    """What has to be true before a person's key works: still a member, and nobody paused them."""
    m, p = db.members.c, db.people.c
    return (select(or_(m.paused_at.is_not(None), p.paused_at.is_not(None)).label("paused")).join(db.people, p.id == m.person_id)
            .where((m.workspace_id == key["workspace_id"]) & (m.person_id == key["person_id"])))


@router.get("/mine")
async def my_use(workspace: Workspace, service: Service):
    if not workspace["person_id"]:
        raise Problem(409, "This needs an account.")
    key = await own_key(service, workspace["id"], workspace["person_id"])
    r = db.requests.c
    since = service.month_start_ms()
    total = await service.one(select(func.count().label("requests"), func.sum(case((r.status == "ok", 1), else_=0)).label("answered"),
                                     func.sum(r.cost).label("cost")).where((r.key_id == key["id"]) & (r.at_ms >= since)))
    last = await service.rows(select(r.id, r.at_ms, r.route, r.status, r.target, r.ms, r.cost).where(r.key_id == key["id"]).order_by(r.at_ms.desc()).limit(20))
    return {"company": workspace["name"], "role": workspace["role"], "hint": key["hint"], "rpm": key["rpm"], "budget_usd": key["budget_usd"],
            "requests": total["requests"], "answered": int(total["answered"] or 0), "spent_usd": int(total["cost"] or 0) / 1e6,
            "latest": [{**{k: v for k, v in x.items() if k != "cost"}, "cost_usd": x["cost"] / 1e6} for x in last]}


@router.post("/mine/key")
async def new_secret(workspace: Workspace, service: Service):
    """The same key gets a new secret, so its limits and what was spent stay. The old secret stops at once."""
    if not workspace["person_id"]:
        raise Problem(409, "This needs an account.")
    row, secret = await own_key(service, workspace["id"], workspace["person_id"]), secrets.token("gw_")
    await service.write(update(db.keys).where(db.keys.c.id == row["id"]).values(key_hash=secrets.fingerprint(secret), hint=secret[-4:]))
    await service.forget(workspace["id"])
    return {"key": secret}  # shown once


# ---- people
async def people_in(service, workspace_id, you=None, usage=True):
    m, p, about, k, r = db.members.c, db.people.c, db.profiles.c, db.keys.c, db.requests.c
    people = await service.rows(
        select(m.id, m.role, m.created_at, m.paused_at, p.id.label("person_id"), p.email, p.seen_at, about.details, about.photo_at.label("photo"))
        .select_from(db.members.join(db.people, p.id == m.person_id).outerjoin(db.profiles, about.person_id == p.id))
        .where(m.workspace_id == workspace_id).order_by(m.created_at, m.id))
    keys = {x["person_id"]: x for x in await service.rows(select(k.person_id, k.id, k.rpm, k.budget_usd, k.hint).where(
        (k.workspace_id == workspace_id) & k.person_id.is_not(None)))} if usage else {}
    used = {x["key_id"]: x for x in await service.rows(
        select(r.key_id, func.count().label("requests"), func.sum(r.cost).label("cost"), func.max(r.at_ms).label("last"))
        .where((r.workspace_id == workspace_id) & (r.at_ms >= service.month_start_ms())).group_by(r.key_id))} if usage else {}
    found = []
    for x in people:
        person = x.pop("person_id")
        row = {**x, "you": person == you, "details": profile.Profile(**(x["details"] or {})).model_dump()}
        if usage:
            key = keys.get(person) or {"id": None, "hint": "", **FIRST_LIMITS.get(x["role"], TEAM_LIMITS)}
            spent = used.get(key["id"], {"requests": 0, "cost": 0, "last": None})
            row |= {"person_id": person, "rpm": key["rpm"], "budget_usd": key["budget_usd"], "has_key": bool(key["hint"]), "requests": spent["requests"],
                    "spent_usd": int(spent["cost"] or 0) / 1e6, "last_request": spent["last"] and spent["last"] // 1000}
        else:
            row = {f: v for f, v in row.items() if f not in ("paused_at", "seen_at")}
        found.append(row)
    return found


async def open_invites(service, workspace_id):
    i = db.invites.c
    return await service.rows(select(i.id, i.role, i.expires_at).where(
        (i.workspace_id == workspace_id) & i.used_at.is_(None) & (i.expires_at > db.now())).order_by(i.created_at.desc()))


async def places_taken(service, workspace_id):
    n = await service.one(select(func.count().label("n")).select_from(db.members).where(db.members.c.workspace_id == workspace_id))
    return n["n"]


async def need_a_place(service, workspace, waiting=0):
    """`waiting` are invitations that nobody has used yet. They hold their place."""
    plan = plan_of(workspace)
    if await places_taken(service, workspace["id"]) + waiting >= plan["people"]:
        raise Problem(409, f"The {plan['name']} plan has room for {plan['people']} people, and open invitations count too.")


@router.get("/members")
async def list_members(workspace: Workspace, service: Service):
    owner = workspace["role"] == "owner"
    return {"members": await people_in(service, workspace["id"], workspace["person_id"], usage=owner),
            "invites": await open_invites(service, workspace["id"]) if owner else [],
            "plan": plan_of(workspace), "asked_for_business": bool(workspace["wants_plan_at"])}


class Change(Form):
    role: Role | None = None
    rpm: int | None = Field(None, ge=1, le=600)
    budget_usd: float | None = Field(None, gt=0, le=1000)
    paused: bool | None = None


async def keep_an_owner(service, member):
    m = db.members.c
    others = await service.one(select(func.count().label("n")).where(
        (m.workspace_id == member["workspace_id"]) & (m.role == "owner") & m.paused_at.is_(None) & (m.id != member["id"])))
    if member["role"] == "owner" and not others["n"]:
        raise Problem(409, "A workspace needs an owner who can work. Make someone else an owner first.")


async def email_of(service, member):
    return (await service.one(select(db.people.c.email).where(db.people.c.id == member["person_id"])))["email"]


async def change(service, member, body, who):
    """Used by the owner of the company and by the host. Returns nothing; every step is written to the activity log."""
    id_, m, k, s = member["workspace_id"], db.members.c, db.keys.c, db.sessions.c
    email, done, queries = await email_of(service, member), [], []
    if (body.role and body.role != "owner") or body.paused:
        await keep_an_owner(service, member)
    if body.role and body.role != member["role"]:
        queries.append(update(db.members).where(m.id == member["id"]).values(role=body.role))
        done.append(f"{email} is now {body.role}")
    limits = {f: v for f, v in (("rpm", body.rpm), ("budget_usd", body.budget_usd)) if v is not None}
    if limits:
        key = await own_key(service, id_, member["person_id"])
        queries.append(update(db.keys).where(k.id == key["id"]).values(**limits))
        after = {**key, **limits}
        done.append(f"{email} may send {after['rpm']} requests a minute and spend ${after['budget_usd']:g} a month")
    if body.paused is not None and body.paused != bool(member["paused_at"]):
        queries.append(update(db.members).where(m.id == member["id"]).values(paused_at=db.now() if body.paused else None))
        if body.paused:
            queries.append(delete(db.sessions).where((s.workspace_id == id_) & (s.person_id == member["person_id"])))
        done.append(f"{email} was {'paused' if body.paused else 'let in again'}")
    if queries:
        await service.write(*queries)
        await service.forget(id_)
    for text in done:
        await service.add_event(id_, "members", text, who)


async def take_out(service, member, who):
    await keep_an_owner(service, member)
    id_, s, email = member["workspace_id"], db.sessions.c, await email_of(service, member)
    await service.write(
        delete(db.members).where(db.members.c.id == member["id"]),
        delete(db.sessions).where((s.workspace_id == id_) & (s.person_id == member["person_id"])),
        # If the person is invited again, the old secret must not come back to life.
        update(db.keys).where(db.keys.c.id == key_id_of(id_, member["person_id"])).values(key_hash=secrets.fingerprint(secrets.token()), hint=""))
    await service.forget(id_)
    await service.add_event(id_, "members", f"{email} was removed", who)


@router.put("/members/{member_id}")
async def change_member(member_id: str, body: Change, workspace: Workspace, service: Service):
    member = await find(service, db.members, workspace, member_id, "member")
    if body.paused and member["person_id"] == workspace["person_id"]:
        raise Problem(409, "You cannot pause yourself.")
    await change(service, member, body, workspace["who"])
    return {"ok": True}


@router.delete("/members/{member_id}")
async def remove_member(member_id: str, workspace: Workspace, service: Service):
    await take_out(service, await find(service, db.members, workspace, member_id, "member"), workspace["who"])
    return {"ok": True}


@router.post("/members/ask-for-business")
async def ask_for_business(workspace: Workspace, service: Service):
    """The host sees this on his page and gets in touch. Nothing is bought here."""
    if not workspace["person_id"]:
        raise Problem(409, "This needs an account.")
    if plan_of(workspace)["id"] == "free" and not workspace["wants_plan_at"]:
        await service.write(update(db.workspaces).where(db.workspaces.c.id == workspace["id"]).values(wants_plan_at=db.now()))
        await service.add_event(workspace["id"], "settings", "Asked for the Business plan", workspace["who"])
        service.later(notify.wants_business(service, workspace))
    return {"ok": True}


# ---- the host: all companies
def with_people():
    return db.workspaces.c.id.in_(select(db.members.c.workspace_id))


async def summed_up(service, rows):
    ids, m, p, r = [x["id"] for x in rows], db.members.c, db.people.c, db.requests.c
    inside = await service.rows(select(m.workspace_id, m.role, p.email).join(db.people, p.id == m.person_id).where(m.workspace_id.in_(ids)).order_by(m.created_at, m.id))
    used = {x["workspace_id"]: x for x in await service.rows(select(r.workspace_id, func.count().label("requests"), func.sum(r.cost).label("cost")).where(
        r.workspace_id.in_(ids) & (r.at_ms >= service.month_start_ms())).group_by(r.workspace_id))}
    return [{"id": x["id"], "name": x["name"], "since": x["created_at"], "seen_at": x["seen_at"], "plan": plan_of(x), "paused": bool(x["paused_at"]),
             "wants_business": bool(x["wants_plan_at"]), "owners": [i["email"] for i in inside if i["workspace_id"] == x["id"] and i["role"] == "owner"],
             "people": sum(i["workspace_id"] == x["id"] for i in inside), "requests": used.get(x["id"], {}).get("requests", 0),
             "cost_usd": int(used.get(x["id"], {}).get("cost") or 0) / 1e6} for x in rows]


@hosts.get("")
async def companies(service: Service, search: Annotated[str, Query(max_length=100)] = "", page: Annotated[int, Query(ge=0, le=100000)] = 0):
    w, m, p, size = db.workspaces.c, db.members.c, db.people.c, 50
    wanted = [with_people()]
    if text := search.strip().lower():
        by_person = select(m.workspace_id).join(db.people, p.id == m.person_id).where(p.email.contains(text, autoescape=True))
        wanted.append(or_(func.lower(w.name).contains(text, autoescape=True), w.id.in_(by_person)))
    total = await service.one(select(func.count().label("n")).select_from(db.workspaces).where(*wanted))
    rows = await service.rows(select(db.workspaces).where(*wanted).order_by(case((w.wants_plan_at.is_not(None), 0), else_=1), w.created_at.desc(), w.id).limit(size).offset(page * size))
    return {"total": total["n"], "page_size": size, "companies": await summed_up(service, rows)}


async def company_of(service, id_):
    row = await service.one(select(db.workspaces).where((db.workspaces.c.id == id_) & with_people()))
    if not row:
        raise Problem(404, "This company does not exist any more.")
    return row


@hosts.get("/{id_}")
async def company(id_: str, service: Service):
    row, e = await company_of(service, id_), db.events.c
    known, = await summed_up(service, [row])
    g, m = db.google_accounts.c, db.members.c
    proven = await service.rows(select(m.id, g.email).join(db.google_accounts, g.person_id == m.person_id).where(m.workspace_id == id_))
    hosts_inside = {x["id"] for x in proven if is_host(x["email"])}
    return {**known, "members": [{**x, "host": x["id"] in hosts_inside} for x in await people_in(service, id_)], "invites": len(await open_invites(service, id_)),
            "plans": [{"id": k, **v} for k, v in PLANS.items()],
            "events": await service.rows(select(e.id, e.text, e.who, e.created_at).where(e.workspace_id == id_).order_by(e.created_at.desc()).limit(20))}


class CompanyChange(Form):
    plan: Literal["free", "business"] | None = None
    paused: bool | None = None


async def not_the_hosts_own(service, id_):
    g, m = db.google_accounts.c, db.members.c
    inside = await service.rows(select(g.email).join(db.members, m.person_id == g.person_id).where(m.workspace_id == id_))
    if any(is_host(x["email"]) for x in inside):
        raise Problem(409, "You are in this company yourself, so it cannot be paused or deleted from here.")


@hosts.put("/{id_}")
async def change_company(id_: str, body: CompanyChange, service: Service):
    row, w, done = await company_of(service, id_), db.workspaces.c, []
    if body.paused:
        await not_the_hosts_own(service, id_)
    if body.plan and body.plan != plan_of(row)["id"]:
        await service.write(update(db.workspaces).where(w.id == id_).values(plan=body.plan, wants_plan_at=None))
        done.append(f"The plan is now {PLANS[body.plan]['name']}")
    if body.paused is not None and body.paused != bool(row["paused_at"]):
        await service.write(update(db.workspaces).where(w.id == id_).values(paused_at=db.now() if body.paused else None),
                            *([delete(db.sessions).where(db.sessions.c.workspace_id == id_)] if body.paused else []))
        done.append("The company was paused" if body.paused else "The company works again")
    await service.forget(id_)
    for text in done:
        await service.add_event(id_, "settings", text, "Host")
    return {"ok": True}


@hosts.delete("/{id_}")
async def delete_company(id_: str, service: Service):
    """The people keep their accounts. Everything else of the company goes."""
    await company_of(service, id_)
    await not_the_hosts_own(service, id_)
    await service.write(delete(db.workspaces).where(db.workspaces.c.id == id_))
    await service.forget(id_)
    return {"ok": True}


async def member_in(service, id_, member_id):
    return await find(service, db.members, await company_of(service, id_), member_id, "member")


async def not_a_host(service, member):
    g = db.google_accounts.c
    google = await service.one(select(g.email).where(g.person_id == member["person_id"]))
    if google and is_host(google["email"]):
        raise Problem(409, "This is a host.")


@hosts.put("/{id_}/members/{member_id}")
async def host_changes_member(id_: str, member_id: str, body: Change, service: Service):
    member = await member_in(service, id_, member_id)
    if body.paused:
        await not_a_host(service, member)
    await change(service, member, body, "Host")
    return {"ok": True}


@hosts.delete("/{id_}/members/{member_id}")
async def host_removes_member(id_: str, member_id: str, service: Service):
    member = await member_in(service, id_, member_id)
    await not_a_host(service, member)
    await take_out(service, member, "Host")
    return {"ok": True}
