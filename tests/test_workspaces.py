import asyncio
import json

import httpx
import pytest

from workspaces import secrets


class Console:
    """One browser with its own cookie jar."""

    def __init__(self, base, address):
        self.c = httpx.AsyncClient(base_url=base, timeout=20, headers={"x-console": "1", "x-forwarded-for": address})

    async def __call__(self, method, path, body=None, expect=200):
        r = await self.c.request(method, "/api" + path, json=body)
        assert r.status_code == expect, (r.status_code, r.text)
        return r.json()

    async def key(self, **options):
        return (await self("POST", "/keys", {"name": "app", **options}))["key"]

    async def chat(self, key, model="main", text="hello", **body):
        return await self.c.post("/v1/chat/completions", headers={"authorization": f"Bearer {key}"},
                                 json={"model": model, "messages": [{"role": "user", "content": text}], **body})


@pytest.fixture
async def open_console(api, stack):
    made = []

    async def make(guest=True, gw=0):
        console = Console(stack["gw"][gw], f"10.0.0.{len(made)}")
        made.append(console)
        if guest:
            await console("POST", "/guest")
        return console
    yield make
    for console in made:
        await console.c.aclose()


async def saved(console, count, path="/requests"):
    for _ in range(40):
        rows = await console("GET", path)
        if len(rows) >= count:
            return rows
        await asyncio.sleep(0.1)
    raise AssertionError(f"only {len(rows)} requests were saved")


async def test_new_workspace_works_at_once(open_console):
    me = await open_console()
    assert [p["name"] for p in (await me("GET", "/providers"))["providers"]] == ["Gemini 3.8 Flash", "Gemini 3.5 Flash-Lite", "Llama 3.2"]
    key = await me.key()
    r = await me.chat(key)
    assert r.status_code == 200 and r.json()["model"] == "Gemini 3.8 Flash/simulated"
    row, = await saved(me, 1)
    assert row["route"] == "main" and row["key"] == "app" and row["cost_usd"] > 0 and row["question"] is None
    assert row["attempts"][0]["outcome"] == "ok" and row["attempts"][0]["at"] >= 0
    assert (await me("GET", "/keys"))[0]["requests"] == 1


async def test_nothing_crosses_between_workspaces(open_console):
    a, b = await open_console(), await open_console()
    route = (await a("GET", "/routes"))[0]
    provider = (await a("GET", "/providers"))["providers"][0]
    key = await a.key()
    key_id = (await a("GET", "/keys"))[0]["id"]
    await a.chat(key)
    await saved(a, 1)
    form = {k: route[k] for k in ("name", "targets", "hedge", "cache", "learn")}
    assert await b("GET", "/requests") == [] and await b("GET", "/keys") == []
    await b("PUT", f"/routes/{route['id']}", form, expect=404)
    await b("DELETE", f"/routes/{route['id']}", expect=404)
    await b("DELETE", f"/keys/{key_id}", expect=404)
    await b("DELETE", f"/providers/{provider['id']}", expect=404)
    await b("GET", f"/providers/{provider['id']}/models", expect=404)
    await b("POST", "/routes", {**form, "name": "stolen"}, expect=400)  # uses a provider of workspace A
    assert (await a.chat(key)).status_code == 200


async def test_breaking_a_provider_only_affects_my_workspace(open_console):
    a, b = await open_console(), await open_console()
    keys = await a.key(), await b.key()
    await a("PUT", "/lab/alpha", {"mode": "error"})
    for _ in range(4):
        r = await a.chat(keys[0])
        assert r.json()["model"] == "Gemini 3.5 Flash-Lite/simulated"
    assert (await b.chat(keys[1])).json()["model"] == "Gemini 3.8 Flash/simulated"
    assert (await a("GET", "/live"))["lines"]["Gemini 3.8 Flash/simulated"]["breaker"] == "open"
    assert (await b("GET", "/live"))["lines"]["Gemini 3.8 Flash/simulated"]["breaker"] == "closed"
    assert "line_closed" in [e["kind"] for e in await a("GET", "/events")]


async def test_route_changes_and_revoked_keys_take_effect(open_console):
    me = await open_console()
    key = await me.key()
    await me.chat(key)
    route = (await me("GET", "/routes"))[0]
    form = {k: route[k] for k in ("name", "targets", "hedge", "cache", "learn")}
    await me("PUT", f"/routes/{route['id']}", {**form, "targets": form["targets"][::-1]})
    assert (await me.chat(key)).json()["model"] == "Llama 3.2/simulated"
    await me("DELETE", f"/keys/{(await me('GET', '/keys'))[0]['id']}")
    assert (await me.chat(key)).status_code == 401
    provider = (await me("GET", "/providers"))["providers"][0]
    assert "main" in (await me("DELETE", f"/providers/{provider['id']}", expect=409))["error"]["message"]


async def test_account_keeps_the_workspace(open_console):
    me, elsewhere = await open_console(), await open_console(guest=False, gw=1)
    account = {"email": f"{id(me)}@Example.com", "password": "correct horse"}
    await me("POST", "/account", account)
    key = await me.key()
    await elsewhere("GET", "/me", expect=401)
    await elsewhere("POST", "/login", {**account, "password": "wrong password"}, expect=401)
    await elsewhere("POST", "/login", account)
    assert (await elsewhere("GET", "/keys"))[0]["hint"] == key[-4:]
    await elsewhere("POST", "/logout")
    await elsewhere("GET", "/me", expect=401)
    other = await open_console()
    await other("POST", "/account", account, expect=409)


async def test_other_websites_cannot_act_for_me(open_console):
    me = await open_console()
    r = await me.c.request("DELETE", "/api/workspace", headers={"x-console": ""})
    assert r.status_code == 403
    cookie = next(iter(me.c.cookies.jar))
    assert cookie.has_nonstandard_attr("HttpOnly") and cookie.path == "/api"


async def test_password_guessing_is_slowed_down(open_console):
    me = await open_console(guest=False)
    codes = []
    for i in range(12):
        r = await me.c.post("/api/login", json={"email": "a@b.co", "password": f"guess number {i}"})
        codes.append(r.status_code)
    assert codes == [401] * 10 + [429] * 2


async def test_text_is_kept_only_when_asked_and_only_masked(open_console):
    me = await open_console()
    key = await me.key()
    await me("PUT", "/settings", {"name": "Mine", "keep_text": True})
    r = await me.chat(key, text="write to ravi@example.in")
    assert "ravi@example.in" in r.text
    row, = await saved(me, 1)
    assert row["question"] == "write to [EMAIL_1]" and "ravi" not in json.dumps(row) and row["masked"] == {"EMAIL": 1}
    await me("PUT", "/settings", {"name": "Mine", "keep_text": False})
    assert (await me("GET", "/requests"))[0]["question"] is None


async def test_budget_survives_an_emptied_redis(open_console, stack):
    me = await open_console()
    key = await me.key(budget_usd=0.02)  # the worst case of one call is about 0.0009
    for _ in range(3):
        assert (await me.chat(key, max_tokens=100)).status_code == 200
    spent = sum(r["cost_usd"] for r in await saved(me, 3))
    stack["redis"].flushall()
    other = await open_console(guest=False, gw=1)  # a gateway that has nothing in memory
    assert (await other.chat(key, max_tokens=100)).status_code == 200
    counted = [int(stack["redis"].get(k)) for k in stack["redis"].scan_iter("budget:*:spent")]
    assert counted[0] / 1e6 > spent


async def test_stats_filters_and_playground(open_console):
    me = await open_console()
    ask = {"model": "main", "messages": [{"role": "user", "content": "hi"}]}
    assert (await me("POST", "/playground", ask))["model"] == "Gemini 3.8 Flash/simulated"
    await me("PUT", "/lab/alpha", {"mode": "error"})
    await me("POST", "/playground", ask)
    await saved(me, 2)
    assert len(await me("GET", "/requests?show=rescued")) == 1 and await me("GET", "/requests?show=failed") == []
    totals = (await me("GET", "/stats?period=15m"))["totals"]
    assert (totals["requests"], totals["rescued"]) == (2, 1)
    assert [k["name"] for k in await me("GET", "/keys")] == []  # the playground's key stays out of sight


async def test_deleting_a_workspace_removes_everything(open_console):
    me = await open_console()
    key = await me.key()
    await me.chat(key)
    await saved(me, 1)
    await me("DELETE", "/workspace")
    await me("GET", "/me", expect=401)
    assert (await me.chat(key)).status_code == 401


async def test_learning_is_shared_by_the_keys_of_a_workspace(open_console):
    me = await open_console()
    route = (await me("GET", "/routes"))[0]
    form = {k: route[k] for k in ("name", "targets", "hedge", "cache")}
    await me("PUT", f"/routes/{route['id']}", {**form, "learn": True})
    answer = await me("POST", "/playground", {"model": "main", "messages": [{"role": "user", "content": "hi"}]})
    await me("POST", "/feedback", {"id": answer["id"], "good": True})
    await me("POST", "/feedback", {"id": answer["id"], "good": True}, expect=404)
    assert (await me("GET", "/live"))["learned"][0]["votes"] == 1


def test_sealed_keys_open_only_in_their_workspace(monkeypatch):
    monkeypatch.setenv("MASTER_KEY", "one")
    safe = secrets.Safe()
    sealed = safe.seal("provider-key", "a")
    assert safe.open(sealed, "a") == "provider-key" and safe.open(sealed, "b") is None and "provider" not in sealed
    monkeypatch.setenv("MASTER_KEY", "two")
    assert secrets.Safe().open(sealed, "a") is None


@pytest.mark.parametrize("kind,listing,expected", [
    ("gemini", {"models": [{"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
                           {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]}]},
     [{"id": "gemini-3.8-flash", "prices": (1.5, 7.5)}]),
    ("groq", {"data": [{"id": "b"}, {"id": "a"}]}, [{"id": "a", "prices": None}, {"id": "b", "prices": None}]),
    ("openrouter", {"data": [{"id": "x/y", "pricing": {"prompt": "0.0000003", "completion": "0.0000025"}}]},
     [{"id": "x/y", "prices": [0.3, 2.5]}]),
])
async def test_model_lists(kind, listing, expected):
    from workspaces.catalog import CannotList, list_models
    ok = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=listing)))
    assert await list_models(ok, kind, "k") == expected
    bad = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(CannotList):
        await list_models(bad, kind, "k")
