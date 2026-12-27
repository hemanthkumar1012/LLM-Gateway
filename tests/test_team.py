"""People, roles, invitations, the activity log and alerts."""
import asyncio
import csv
import io
import uuid

from tests.test_workspaces import open_console, saved  # noqa: F401

RUN = uuid.uuid4().hex[:8]  # a Postgres keeps the accounts of earlier runs
PASSWORD = "correct horse"


def account(name):
    return {"email": f"{name}-{RUN}@example.com", "password": PASSWORD}


async def with_account(open_console, name):
    me = await open_console()
    me.account = account(name)
    await me("POST", "/account", me.account)
    return me


async def joined(open_console, owner, role, name):
    token = (await owner("POST", "/invites", {"role": role}))["token"]
    me = await open_console(guest=False, gw=1)
    assert (await me("POST", "/invitation", {"token": token}))["role"] == role
    me.account = account(name)
    assert (await me("POST", "/join", {"token": token, "new": True, **me.account}))["role"] == role
    return me, token


async def test_roles(open_console):
    owner = await with_account(open_console, "owner")
    viewer, used = await joined(open_console, owner, "viewer", "viewer")
    editor, _ = await joined(open_console, owner, "editor", "editor")
    late = await open_console(guest=False)
    await late("POST", "/join", {"token": used, "new": True, **account("late")}, expect=404)  # a link works once

    route = (await viewer("GET", "/routes"))[0]
    form = {k: route[k] for k in ("name", "targets", "hedge", "cache", "learn")}
    for method, path, body in (("PUT", f"/routes/{route['id']}", form), ("POST", "/keys", {"name": "x"}), ("POST", "/incidents", {}),
                               ("POST", "/playground", {"model": "main", "messages": [{"role": "user", "content": "x"}]}),
                               ("PUT", "/lab/alpha", {"mode": "error"}), ("DELETE", "/workspace", None)):
        await viewer(method, path, body, expect=403)
    await editor("PUT", f"/routes/{route['id']}", form)
    for method, path, body in (("POST", "/invites", {"role": "owner"}), ("DELETE", "/workspace", None), ("PUT", "/settings", {"name": "x", "keep_text": True}),
                               ("POST", "/providers", {"kind": "gemini", "name": "g", "key": "12345678"})):
        await editor(method, path, body, expect=403)
    log = await owner("GET", "/events")
    assert any(e["who"] == editor.account["email"] and "Route main changed" in e["text"] for e in log)

    people = (await owner("GET", "/members"))["members"]
    me = next(p for p in people if p["you"])
    await owner("PUT", f"/members/{me['id']}", {"role": "viewer"}, expect=409)  # the last owner stays
    await owner("DELETE", f"/members/{next(p['id'] for p in people if p['role'] == 'editor')}")
    await editor("GET", "/routes", expect=401)


async def test_one_account_in_two_workspaces(open_console):
    a, b = await with_account(open_console, "a"), await with_account(open_console, "b")
    token = (await a("POST", "/invites", {"role": "editor"}))["token"]
    await b("POST", "/join", {"token": token, "new": False, **b.account})
    spaces = (await b("GET", "/me"))["workspaces"]
    id_of = {w["role"]: w["id"] for w in spaces}
    assert len(spaces) == 2 and set(id_of) == {"owner", "editor"}
    assert (await b("POST", "/switch", {"id": id_of["owner"]}))["role"] == "owner"
    await a("POST", "/switch", {"id": id_of["owner"]}, expect=404)
    stranger = await open_console()
    await stranger("POST", "/invites", {"role": "owner"}, expect=409)


async def test_export_is_safe_for_spreadsheets(open_console):
    me = await open_console()
    key = await me.key(name="=1+1")
    await me.chat(key)
    await saved(me, 1)
    rows = list(csv.reader(io.StringIO((await me.c.get("/api/requests.csv")).text)))
    assert rows[1][1:5] == ["main", "'=1+1", "ok", "Gemini 3.8 Flash/simulated"] and len(rows) == 2


async def test_alerts(open_console, api, stack):
    me = await open_console()
    base = {"rule": "line_closed", "service": "slack"}
    for url in ("https://hooks.slack.com.evil.io/services/x", "http://hooks.slack.com/services/x", "https://hooks.slack.com/services/../x",
                "https://hooks.slack.com/services@127.0.0.1/"):
        await me("POST", "/alerts", {**base, "url": url}, expect=400)
    await me("PUT", "/settings", {"name": f"Team {id(me)}", "keep_text": False})
    shown = await me("POST", "/alerts", {**base, "service": "test", "url": f"{stack['sim']}/hooks/secret-{id(me)}"})
    assert "secret" not in str(shown) and "secret" not in str(await me("GET", "/alerts"))
    await asyncio.sleep(1.1)  # alerts look only at what happens after they were made
    await me("PUT", "/lab/alpha", {"mode": "error"})
    key = await me.key()
    for _ in range(8):
        await me.chat(key)
    for _ in range(60):
        sent = [h["text"] for h in (await api.c.get(f"{stack['sim']}/hooks")).json() if f"Team {id(me)}" in h["text"]]
        if len(sent) > 1:
            break
        await asyncio.sleep(0.1)
    assert "will arrive here" in sent[0] and "its line was closed" in sent[1]
    await asyncio.sleep(1.2)
    assert len([h for h in (await api.c.get(f"{stack['sim']}/hooks")).json() if f"Team {id(me)}" in h["text"]]) == 2
