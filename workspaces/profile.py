"""The account page: name, photo and contact details. The members of a person's workspaces can see them."""
import base64
import binascii
import re
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Response
from pydantic import AfterValidator, Field, StringConstraints
from pydantic_core import PydanticCustomError
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from . import db
from .common import Form, Problem, Service, Workspace, find, same_site

PHOTO_BYTES = 200_000  # the console makes photos small before it sends them
KINDS = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}

router = APIRouter(prefix="/api", dependencies=[Depends(same_site)])


def link(*hosts):
    def check(value):
        if not value:
            return value
        value = value if "://" in value else f"https://{value}"
        parts = urlsplit(value)
        host = (parts.hostname or "").removeprefix("www.")
        if parts.scheme not in ("https", "http") or "." not in host or any(c.isspace() for c in value):
            raise PydanticCustomError("link", "This is not a web address.")
        if hosts and not any(host == h or host.endswith("." + h) for h in hosts):
            raise PydanticCustomError("link", f"This should be an address on {hosts[0]}.")
        return value
    return Annotated[str, StringConstraints(strip_whitespace=True, max_length=200), AfterValidator(check)]


def line(length):
    return Annotated[str, StringConstraints(strip_whitespace=True, max_length=length)]


def phone_number(value):
    if value and not re.fullmatch(r"\+?[0-9][0-9 ()-]{5,22}", value):
        raise PydanticCustomError("phone", "Use only digits, spaces and a plus sign, for example +91 98765 43210.")
    return value


class Profile(Form):
    name: line(60) = ""
    headline: line(80) = ""
    about: line(300) = ""
    phone: Annotated[line(24), AfterValidator(phone_number)] = ""
    city: line(60) = ""
    website: link() = ""
    github: link("github.com") = ""
    linkedin: link("linkedin.com") = ""


def kind_of(photo):
    return next((kind for start, kind in KINDS.items() if photo.startswith(start)), None)


async def look_up(service, person_id):
    """Everything but the photo itself, which is loaded on its own."""
    p = db.profiles.c
    row = await service.one(select(p.details, p.photo_at).where(p.person_id == person_id))
    return {**Profile().model_dump(), **(row["details"] if row else {}), "photo": row["photo_at"] if row else None}


async def save(service, person_id, **values):
    there = update(db.profiles).where(db.profiles.c.person_id == person_id).values(**values)
    changed, = await service.write(there)
    if not changed:
        try:
            await service.write(insert(db.profiles).values(person_id=person_id, **{"details": {}, **values}))
        except IntegrityError:  # two tabs at the same moment
            await service.write(there)


def account_of(workspace):
    if not workspace["person_id"]:
        raise Problem(409, "Add an account to this workspace first.")
    return workspace["person_id"]


@router.get("/account")
async def show_account(workspace: Workspace, service: Service):
    person = account_of(workspace)
    row = await service.one(select(db.people.c.created_at).where(db.people.c.id == person))
    return {"email": workspace["who"], "since": row["created_at"], **await look_up(service, person)}


@router.put("/account/profile")
async def save_profile(body: Profile, workspace: Workspace, service: Service):
    await save(service, account_of(workspace), details=body.model_dump())
    return await show_account(workspace, service)


class Photo(Form):
    image: str = Field(max_length=PHOTO_BYTES * 4 // 3 + 4)  # base64


@router.put("/account/photo")
async def save_photo(body: Photo, workspace: Workspace, service: Service):
    person = account_of(workspace)
    try:
        photo = base64.b64decode(body.image, validate=True)
    except binascii.Error:
        photo = b""
    if not kind_of(photo):
        raise Problem(422, "This is not a photo. Use a JPEG or PNG file.")
    before = (await look_up(service, person))["photo"] or 0
    await save(service, person, photo=photo, photo_at=max(db.now(), before + 1))
    return await show_account(workspace, service)


@router.delete("/account/photo")
async def remove_photo(workspace: Workspace, service: Service):
    await save(service, account_of(workspace), photo=None, photo_at=None)
    return await show_account(workspace, service)


async def send_photo(service, person_id):
    row = await service.one(select(db.profiles.c.photo).where(db.profiles.c.person_id == person_id))
    if not row or not row["photo"]:
        raise Problem(404, "There is no photo.")
    return Response(row["photo"], media_type=kind_of(row["photo"]),
                    headers={"cache-control": "private, max-age=86400", "x-content-type-options": "nosniff"})


@router.get("/account/photo")
async def my_photo(workspace: Workspace, service: Service):
    return await send_photo(service, account_of(workspace))


@router.get("/members/{member_id}/photo")
async def photo_of_a_member(member_id: str, workspace: Workspace, service: Service):
    member = await find(service, db.members, workspace, member_id, "member")
    return await send_photo(service, member["person_id"])
