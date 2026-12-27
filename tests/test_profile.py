"""The account page: who may see and change a photo and contact details."""
import base64

import httpx
import pytest

from tests.test_team import PASSWORD, RUN, joined, with_account
from tests.test_workspaces import open_console  # noqa: F401
from workspaces import profile
from workspaces.google import fetch_photo

JPEG = b"\xff\xd8\xff\xe0" + b"photo" * 20
PNG = b"\x89PNG\r\n\x1a\n" + b"photo" * 20
FULL = {"name": "Asha Rao", "headline": "Backend developer", "about": "Likes trains", "phone": "+91 98765 43210", "city": "Tirupati",
        "website": "example.com", "github": "github.com/asha", "linkedin": "https://www.linkedin.com/in/asha"}


def packed(photo):
    return {"image": base64.b64encode(photo).decode()}


async def test_details_are_saved_and_the_team_sees_them(open_console):
    owner = await with_account(open_console, "p-owner")
    empty = await owner("GET", "/account")
    assert empty["name"] == "" and empty["photo"] is None and empty["email"] == owner.account["email"]
    saved = await owner("PUT", "/account/profile", FULL)
    assert saved["website"] == "https://example.com" and saved["github"] == "https://github.com/asha"
    assert (await owner("GET", "/me"))["person"] == {"name": "Asha Rao", "photo": None}

    viewer, _ = await joined(open_console, owner, "viewer", "p-viewer")
    assert (await viewer("PUT", "/account/profile", {"name": "Ravi"}))["name"] == "Ravi"  # a viewer owns his own page
    seen = {m["email"]: m["details"] for m in (await viewer("GET", "/members"))["members"]}
    assert seen[owner.account["email"]]["phone"] == FULL["phone"] and seen[viewer.account["email"]]["name"] == "Ravi"
    assert (await owner("GET", "/account"))["name"] == "Asha Rao"


async def test_photo(open_console):
    owner = await with_account(open_console, "p-photo")
    viewer, _ = await joined(open_console, owner, "viewer", "p-looker")
    stranger = await with_account(open_console, "p-stranger")
    first = (await owner("PUT", "/account/photo", packed(JPEG)))["photo"]
    second = (await owner("PUT", "/account/photo", packed(PNG)))["photo"]
    assert second > first  # a new address, or browsers would show the old one
    r = await owner.c.get("/api/account/photo")
    assert r.content == PNG and r.headers["content-type"] == "image/png" and r.headers["x-content-type-options"] == "nosniff"
    member = next(m for m in (await viewer("GET", "/members"))["members"] if m["photo"])
    assert (await viewer.c.get(f"/api/members/{member['id']}/photo")).content == PNG
    await stranger("GET", f"/members/{member['id']}/photo", expect=404)
    assert (await owner("DELETE", "/account/photo"))["photo"] is None
    await owner("GET", "/account/photo", expect=404)


@pytest.mark.parametrize("change", [
    {"website": "javascript:alert(1)"}, {"website": "javascript://example.com/%0aalert(1)"}, {"website": "not an address"},
    {"github": "https://github.com.evil.example/x"}, {"linkedin": "https://example.com/in/x"},
    {"phone": "call me"}, {"name": "x" * 61}, {"about": "x" * 301}, {"email": "other@example.com"}])
async def test_bad_details_are_refused(open_console, change):
    me = await open_console()
    await me("PUT", "/account/profile", change, expect=400)


async def test_bad_photos_and_guests(open_console):
    guest = await open_console()
    await guest("GET", "/account", expect=409)
    await guest("PUT", "/account/profile", FULL, expect=409)
    me = await with_account(open_console, "p-bad")
    for bad in (b"<svg onload=alert(1)>", b"<html>", b""):
        await me("PUT", "/account/photo", packed(bad), expect=422)
    await me("PUT", "/account/photo", {"image": "%%%"}, expect=422)
    await me("PUT", "/account/photo", packed(JPEG + b"x" * profile.PHOTO_BYTES), expect=400)
    r = await me.c.put("/api/account/profile", json=FULL, headers={"x-console": ""})
    assert r.status_code == 403


async def test_a_deleted_account_takes_the_photo_with_it(open_console):
    me = await with_account(open_console, "p-gone")
    await me("PUT", "/account/photo", packed(JPEG))
    await me("DELETE", "/account")
    await me("POST", "/guest")
    await me("POST", "/account", me.account)
    assert (await me("GET", "/account"))["photo"] is None


async def test_photos_come_only_from_google():
    asked = []

    def answer(request):
        asked.append(str(request.url))
        return httpx.Response(302 if "moved" in request.url.path else 200, content=b"<html>" if "page" in request.url.path else JPEG,
                              headers={"location": "http://127.0.0.1/"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as c:
        assert await fetch_photo(c, "https://lh3.googleusercontent.com/a/me") == JPEG
        assert await fetch_photo(c, "https://lh3.googleusercontent.com/page") is None
        assert await fetch_photo(c, "https://lh3.googleusercontent.com/moved") is None
        assert len(asked) == 3
        for bad in ("", "http://lh3.googleusercontent.com/a", "https://127.0.0.1/a", "https://googleusercontent.com.evil.example/a", "file:///etc/passwd"):
            assert await fetch_photo(c, bad) is None
        assert len(asked) == 3


async def test_creating_an_account_without_looking_around_first(open_console):
    me, again = await open_console(guest=False), await open_console(guest=False)
    new = {"name": " Asha Rao ", "email": f"p-fresh-{RUN}@example.com", "password": PASSWORD}
    made = await me("POST", "/register", new)
    assert made["email"] == new["email"] and made["role"] == "owner" and made["person"]["name"] == "Asha Rao"
    assert len(await me("GET", "/providers"))
    await again("POST", "/register", new, expect=409)
    await again("GET", "/me", expect=401)
    assert (await again("POST", "/login", {"email": new["email"], "password": PASSWORD}))["id"] == made["id"]
    await again("POST", "/register", {**new, "email": "x@example.com", "password": "short"}, expect=400)
