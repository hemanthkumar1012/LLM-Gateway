"""Companies: what an owner decides about people, and what the host decides about companies."""
import asyncio
import uuid

import httpx

from test_google import RUN as G, browser, door, mail  # noqa: F401  (fixtures)
from test_host import HOST
from test_team import account, joined, with_account
from test_workspaces import open_console  # noqa: F401

ASK = {"model": "main", "messages": [{"role": "user", "content": "x"}], "max_tokens": 50}


async def call(url, key):
    async with httpx.AsyncClient(trust_env=False, timeout=20) as c:
        r = await c.post(f"{url}/v1/chat/completions", json=ASK, headers={"authorization": f"Bearer {key}", "cache-control": "no-cache"})
        return r.status_code, r.json()


def named(people, who):
    return next(p for p in people if p["email"] == who.account["email"])


async def test_a_user_asks_and_sees_only_his_own_use(open_console, stack):
    owner = await with_account(open_console, "c-owner")
    user, _ = await joined(open_console, owner, "user", "c-user")
    await user("POST", "/playground", ASK)
    assert (await user("GET", "/me"))["role"] == "user" and await user("GET", "/routes")
    route = (await owner("GET", "/routes"))[0]
    for method, path, body in (("GET", "/requests", None), ("GET", "/members", None), ("GET", "/keys", None), ("GET", "/providers", None), ("GET", "/events", None),
                               ("GET", "/requests.csv", None), ("POST", "/keys", {"name": "x"}), ("POST", "/routes", {}), ("PUT", f"/routes/{route['id']}", {}),
                               ("DELETE", "/workspace", None), ("POST", "/invites", {"role": "user"}), ("POST", "/incidents", {})):
        r = await user.c.request(method, f"/api{path}", json=body)
        assert r.status_code == 403, (method, path, r.status_code)
    url = str(user.c.base_url).removesuffix("/")
    first = (await user("POST", "/mine/key"))["key"]
    assert (await call(url, first))[0] == 200
    second = (await user("POST", "/mine/key"))["key"]
    assert (await call(url, first))[0] == 401 and (await call(url, second))[0] == 200  # a new secret ends the old one
    await saved_requests(owner, 3)
    mine = await user("GET", "/mine")
    assert mine["requests"] == 3 and mine["hint"] == second[-4:] and mine["spent_usd"] > 0 and (mine["rpm"], mine["budget_usd"]) == (60, 5)
    row = named((await owner("GET", "/members"))["members"], user)
    assert row["requests"] == 3 and abs(row["spent_usd"] - mine["spent_usd"]) < 1e-9 and row["has_key"]
    assert (await owner("GET", "/keys")) == []  # a person's key is not in the list of app keys


async def saved_requests(owner, n):
    for _ in range(60):
        if sum(p["requests"] for p in (await owner("GET", "/members"))["members"]) >= n:
            return
        await asyncio.sleep(.1)
    raise AssertionError("the requests were not saved")


async def test_limits_hold_in_the_console_and_outside(open_console):
    owner = await with_account(open_console, "c-limits")
    user, _ = await joined(open_console, owner, "user", "c-limited")
    url, id_ = str(user.c.base_url).removesuffix("/"), named((await owner("GET", "/members"))["members"], user)["id"]
    key = (await user("POST", "/mine/key"))["key"]
    await owner("PUT", f"/members/{id_}", {"rpm": 2})
    await user("POST", "/playground", ASK)
    assert (await call(url, key))[0] == 200
    status, body = await call(url, key)  # the third in this minute, no matter where the others came from
    assert status == 429, body
    assert (await user.c.post("/api/playground", json=ASK)).status_code == 429
    await owner("PUT", f"/members/{id_}", {"rpm": 100, "budget_usd": 0.0000001})
    await asyncio.sleep(1.5)  # the allowance of the minute fills up again
    status, body = await call(url, key)
    assert body["error"]["code"] == "budget_exceeded", (status, body)
    await user("PUT", f"/members/{id_}", {"budget_usd": 100}, expect=403)
    await owner("PUT", f"/members/{id_}", {"budget_usd": -1}, expect=400)
    await owner("PUT", f"/members/{id_}", {"budget_usd": 5})
    assert (await call(url, key))[0] == 200


async def test_pausing_and_removing_a_person(open_console):
    owner = await with_account(open_console, "c-pause")
    user, _ = await joined(open_console, owner, "user", "c-paused")
    url, people = str(user.c.base_url).removesuffix("/"), (await owner("GET", "/members"))["members"]
    id_, me = named(people, user)["id"], next(p for p in people if p["you"])["id"]
    key = (await user("POST", "/mine/key"))["key"]
    await owner("PUT", f"/members/{me}", {"paused": True}, expect=409)
    await owner("PUT", f"/members/{id_}", {"paused": True})
    await user("GET", "/me", expect=401)
    status, body = await call(url, key)
    assert status == 403 and body["error"]["code"] == "paused"
    r = await user.c.post("/api/login", json=user.account)
    assert r.status_code == 403 and "paused" in r.json()["error"]["message"]
    await owner("PUT", f"/members/{id_}", {"paused": False})
    await user("POST", "/login", user.account)
    assert (await call(url, key))[0] == 200
    await owner("DELETE", f"/members/{id_}")
    assert (await call(url, key))[0] == 401
    token = (await owner("POST", "/invites", {"role": "user"}))["token"]
    await user("POST", "/join", {"token": token, "new": False, **user.account})
    assert (await call(url, key))[0] == 401  # back in, but the old secret stays dead
    log = [e["text"] for e in await owner("GET", "/events")]
    assert any("was paused" in t for t in log) and any("let in again" in t for t in log)


async def test_the_free_plan_has_three_places(open_console):
    owner = await with_account(open_console, "c-full")
    assert (await owner("GET", "/members"))["plan"] == {"id": "free", "name": "Free", "people": 3}
    await joined(open_console, owner, "user", "c-full-1")
    late = (await owner("POST", "/invites", {"role": "user"}))["token"]
    await owner("POST", "/invites", {"role": "user"}, expect=409)  # an open invitation holds its place
    one = (await owner("GET", "/members"))["invites"][0]["id"]
    await owner("DELETE", f"/invites/{one}")
    await joined(open_console, owner, "user", "c-full-2")
    assert late
    await owner("POST", "/members/ask-for-business")
    assert (await owner("GET", "/members"))["asked_for_business"] is True


async def test_the_host_controls_every_company(browser):  # noqa: F811
    host, owner, user = browser(), browser(), browser()
    await host.google(HOST)
    await owner.google(mail("h-owner"))
    company = (await owner("GET", "/me"))["id"]
    name = f"Acme {uuid.uuid4().hex[:6]}"
    await owner("PUT", "/settings", {"name": name, "keep_text": False})
    token = (await owner("POST", "/invites", {"role": "user"}))["token"]
    await user("POST", "/join", {"token": token, "new": True, "email": mail("h-user"), "password": "correct horse"})
    url, key = str(user.c.base_url).removesuffix("/"), (await user("POST", "/mine/key"))["key"]
    await owner("POST", "/members/ask-for-business")

    seen = await host("GET", f"/host/companies?search={name.lower().replace(' ', '%20')}")
    assert seen["total"] == 1 and seen["companies"][0]["wants_business"] and seen["companies"][0]["people"] == 2
    assert seen["companies"][0]["owners"] == [mail("h-owner")]
    assert (await host("GET", f"/host/companies?search={mail('h-user')}"))["total"] == 1
    await host("PUT", f"/host/companies/{company}", {"plan": "business"})
    assert (await owner("GET", "/members"))["plan"]["people"] == 25 and (await owner("GET", "/members"))["asked_for_business"] is False
    member = next(m for m in (await host("GET", f"/host/companies/{company}"))["members"] if m["email"] == mail("h-user"))["id"]
    await host("PUT", f"/host/companies/{company}/members/{member}", {"budget_usd": 1.5, "role": "editor"})
    assert (await user("GET", "/mine"))["budget_usd"] == 1.5 and (await user("GET", "/me"))["role"] == "editor"

    await host("PUT", f"/host/companies/{company}", {"paused": True})
    await owner("GET", "/me", expect=401)
    assert (await call(url, key))[0] == 403
    assert await owner.google(mail("h-owner")) == "/console#google=paused"
    await host("PUT", f"/host/companies/{company}", {"paused": False})
    await owner.google(mail("h-owner"))
    assert (await call(url, key))[0] == 200

    person = next(c for c in (await host("GET", f"/host/customers?search={mail('h-user')}"))["customers"])["id"]
    await host("PUT", f"/host/customers/{person}", {"paused": True})
    assert (await call(url, key))[0] == 403
    r = await user.c.post("/api/login", json={"email": mail("h-user"), "password": "correct horse"})
    assert r.status_code == 403
    assert (await owner("GET", "/me"))["id"] == company  # the company itself works on
    await host("PUT", f"/host/customers/{person}", {"paused": False})
    await host("DELETE", f"/host/companies/{company}/members/{member}")
    assert (await call(url, key))[0] == 401

    for method, path, body in (("GET", "", None), ("GET", f"/{company}", None), ("PUT", f"/{company}", {"plan": "business"}), ("DELETE", f"/{company}", None),
                               ("PUT", f"/{company}/members/{member}", {"paused": True}), ("DELETE", f"/{company}/members/{member}", None)):
        await owner(method, f"/host/companies{path}", body, expect=404)  # an owner is no host
    own = (await host("GET", "/me"))["id"]
    await host("PUT", f"/host/companies/{own}", {"paused": True}, expect=409)
    await host("DELETE", f"/host/companies/{own}", expect=409)
    await host("DELETE", f"/host/companies/{company}")
    await owner("GET", "/me", expect=401)
    await owner.google(mail("h-owner"))
    assert (await owner("GET", "/me"))["id"] != company  # the account stays and gets a fresh workspace


async def test_an_owner_cannot_touch_another_company(open_console):
    a, b = await with_account(open_console, "c-a"), await with_account(open_console, "c-b")
    other = (await b("GET", "/members"))["members"][0]["id"]
    await a("PUT", f"/members/{other}", {"role": "viewer"}, expect=404)
    await a("PUT", f"/members/{other}", {"budget_usd": 1}, expect=404)
    await a("DELETE", f"/members/{other}", expect=404)
