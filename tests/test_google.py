"""Sign in with Google, against a pretend Google that keeps to the rules and can also break them."""
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from conftest import ROOT, free_port, wait
from test_workspaces import Console

HOME = "https://gateway.example"
RUN = uuid.uuid4().hex[:8]


class PretendGoogle(BaseHTTPRequestHandler):
    codes, seen = {}, []  # code -> what the user agreed to

    mails, mail_answer = [], (200, {"id": "1"})

    def do_POST(self):
        if self.path == "/emails":
            self.mails.append({"key": self.headers["authorization"], **json.loads(self.rfile.read(int(self.headers["content-length"])))})
            status, body = PretendGoogle.mail_answer
            self.send_response(status)
            self.end_headers()
            return self.wfile.write(json.dumps(body).encode())
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["content-length"])).decode()).items()}
        self.seen.append(form)
        ask = self.codes.pop(form["code"], None)
        proof = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        good = (ask and proof == ask["code_challenge"] and form["client_secret"] == "shh" and form["client_id"] == ask["client_id"]
                and form["redirect_uri"] == ask["redirect_uri"])
        claims = ask and {"iss": "https://accounts.google.com", "aud": ask["client_id"], "exp": time.time() + 300, "nonce": ask["nonce"],
                          "sub": ask["sub"], "email": ask["email"], "email_verified": True, **ask["lies"]}
        part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
        body = json.dumps({"id_token": f"{part({})}.{part(claims)}.x"} if good else {"error": "invalid_grant"}).encode()
        self.send_response(200 if good else 400)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@pytest.fixture(scope="module")
def door(stack):
    google = ThreadingHTTPServer(("127.0.0.1", 0), PretendGoogle)
    threading.Thread(target=google.serve_forever, daemon=True).start()
    port = free_port()
    env = {**os.environ, "GATEWAY_CONFIG": f"{ROOT}/tests/config.yaml", "REDIS_URL": stack["redis_url"], "ADMIN_KEY": "admin", "WORKSPACES": "true",
           "MASTER_KEY": "test", "DATABASE_URL": os.getenv("TEST_DATABASE_URL", ""), "SQLITE_PATH": os.path.join(tempfile.mkdtemp(), "g.db"),
           "SIM_ALPHA_URL": f"{stack['sim']}/alpha", "SIM_BETA_URL": f"{stack['sim']}/beta", "SIMULATOR_URL": stack["sim"], "K_BIG": "big", "K_SLOW": "slow",
           "K_SMALL": "small", "K_MASK": "masked", "GOOGLE_CLIENT_ID": "me", "GOOGLE_CLIENT_SECRET": "shh", "HOST_EMAILS": f"the.host-{RUN}@gmail.com", "PUBLIC_URL": f"{HOME}, http://localhost:8000",
           "RESEND_API_KEY": "re_test", "RESEND_URL": f"http://127.0.0.1:{google.server_port}/emails", "GOOGLE_TOKEN_URL": f"http://127.0.0.1:{google.server_port}/token", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "--log-level", "warning", "--port", str(port), "--factory", "gateway.main:create_app"], cwd=ROOT, env=env)
    try:
        wait(f"http://127.0.0.1:{port}/readyz")
        yield {**stack, "url": f"http://127.0.0.1:{port}"}
    finally:
        proc.terminate()
        google.shutdown()


class Browser(Console):
    async def start(self, purpose="enter", expect=200, origin=HOME, **more):
        r = await self.c.post("/api/google/start", json={"purpose": purpose, **more}, headers={"origin": origin})
        assert r.status_code == expect, r.text
        # The cookie is marked for https, and this test talks http, so it is carried by hand.
        self.trip = r.cookies.get("google_trip") or r.headers.get("set-cookie", "").split("google_trip=")[-1].split(";")[0]
        return {k: v[0] for k, v in parse_qs(urlsplit(r.json()["url"]).query).items()} if expect == 200 else r.json()

    async def back(self, ask, email, sub=None, trip=None, code=None, **lies):
        code = code or uuid.uuid4().hex
        PretendGoogle.codes[code] = {**ask, "email": email, "sub": sub or email, "lies": lies}
        jar = "; ".join([f"google_trip={self.trip if trip is None else trip}", *(f"{k}={v}" for k, v in self.c.cookies.items() if k == "workspace")])
        r = await self.c.get("/api/google/callback", params={"state": ask["state"], "code": code}, headers={"cookie": jar})
        assert r.status_code == 303 and r.headers["location"].startswith(HOME) and r.headers["cache-control"] == "no-store"
        return r.headers["location"].removeprefix(HOME)

    async def google(self, email, purpose="enter", more=None, **options):
        return await self.back(await self.start(purpose, **(more or {})), email, **options)


@pytest.fixture
async def browser(door):
    door["redis"].flushall()
    made = []

    def make():
        b = Browser(door["url"], f"10.1.0.{len(made)}")
        made.append(b)
        return b
    yield make
    for b in made:
        await b.c.aclose()


def mail(name):
    return f"{name}-{RUN}@example.com"


async def test_a_new_person_gets_an_account_and_comes_back_to_it(browser):
    a, b = browser(), browser()
    assert await a.google(mail("asha").upper()) == "/console"
    me = await a("GET", "/me")
    assert me["email"] == mail("asha") and me["role"] == "owner" and me["google"] is True
    assert await b.google(mail("new-address"), sub=mail("asha").upper()) == "/console"  # Google's number counts, not the address
    assert (await b("GET", "/me"))["id"] == me["id"]


async def test_what_google_is_asked(browser):
    ask = await browser().start()
    assert ask["scope"] == "openid email profile" and ask["redirect_uri"] == HOME + "/api/google/callback" and ask["code_challenge_method"] == "S256"
    assert ask["response_type"] == "code" and "shh" not in str(ask)


async def test_a_guest_keeps_the_workspace(browser):
    a = browser()
    before = await a("POST", "/guest")
    assert await a.google(mail("guest"), "keep") == "/console/settings#google=connected"
    after = await a("GET", "/me")
    assert after["id"] == before["id"] and after["email"] == mail("guest") and after["google"]


async def test_a_password_account_is_never_joined_by_its_address(browser):
    """Somebody registers a stranger's address first and hopes to share the account later."""
    thief, victim = browser(), browser()
    await thief("POST", "/guest")
    await thief("POST", "/account", {"email": mail("victim"), "password": "correct horse"})
    assert await victim.google(mail("victim")) == "/console#google=password"
    await victim("GET", "/me", expect=401)
    # The person who knows the password can connect Google, and then both ways lead to the same account.
    assert await thief.google(mail("victim"), "keep") == "/console/account#google=connected"
    assert await victim.google(mail("victim")) == "/console"
    assert (await victim("GET", "/me"))["id"] == (await thief("GET", "/me"))["id"]


async def test_one_google_account_for_one_person(browser):
    a, b = browser(), browser()
    assert await a.google(mail("first")) == "/console"
    await b("POST", "/guest")
    await b("POST", "/account", {"email": mail("second"), "password": "correct horse"})
    assert await b.google(mail("first"), "keep") == "/console/account#google=taken"
    assert await b.google(mail("third"), "keep") == "/console/account#google=connected"
    assert await b.google(mail("fourth"), "keep") == "/console/account#google=other"


async def test_joining_with_an_invitation(browser):
    owner, guest, late = browser(), browser(), browser()
    await owner.google(mail("owner"))
    token = (await owner("POST", "/invites", {"role": "viewer"}))["token"]
    assert await guest.google(mail("member"), "join", {"invitation": token}) == "/console"
    me = await guest("GET", "/me")
    assert me["role"] == "viewer" and me["id"] == (await owner("GET", "/me"))["id"]
    await late.start("join", expect=404, invitation=token)
    # Two people start with the same link; the second one is told.
    token = (await owner("POST", "/invites", {"role": "editor"}))["token"]
    one, two = await guest.start("join", invitation=token), await late.start("join", invitation=token)
    assert await guest.back(one, mail("member")) == "/console"
    assert await late.back(two, mail("late")) == "/console#google=invitation"


async def test_the_way_back_works_once_and_only_in_the_same_browser(browser):
    a, b = browser(), browser()
    ask = await a.start()
    b.trip = ""
    assert await b.back(ask, mail("x")) == "/console#google=expired"  # a link sent to somebody else
    assert await a.back(ask, mail("x")) == "/console#google=expired"  # and it is used up now
    assert await a.back({**await a.start(), "state": "made-up"}, mail("x")) == "/console#google=expired"
    await a("GET", "/me", expect=401)
    await b("GET", "/me", expect=401)


@pytest.mark.parametrize("lie", [{"nonce": "other"}, {"nonce": None}, {"aud": "another-app"}, {"iss": "https://evil.example"}, {"exp": 1}, {"exp": "soon"}])
async def test_a_wrong_answer_opens_nothing(browser, lie):
    a = browser()
    assert await a.back(await a.start(), mail("lie"), **lie) == "/console#google=failed"
    await a("GET", "/me", expect=401)


async def test_an_unconfirmed_address_is_refused(browser):
    assert await browser().google(mail("unconfirmed"), email_verified=False) == "/console#google=unconfirmed"


async def test_a_stolen_code_is_useless_without_the_secret_part(browser):
    a = browser()
    ask = await a.start()
    assert await a.back({**ask, "code_challenge": "of-another-browser"}, mail("y")) == "/console#google=failed"


async def test_saying_no_at_google(browser):
    a = browser()
    ask = await a.start()
    r = await a.c.get("/api/google/callback", params={"state": ask["state"], "error": "access_denied"}, headers={"cookie": f"google_trip={a.trip}"})
    assert r.headers["location"] == HOME + "/console#google=cancelled"


async def test_signing_out_in_between_connects_nothing(browser):
    a = browser()
    await a("POST", "/guest")
    ask = await a.start("keep")
    a.c.cookies.clear()
    await a("POST", "/guest")  # another workspace in the same browser
    assert await a.back(ask, mail("moved")) == "/console/settings#google=expired"
    assert (await a("GET", "/me"))["email"] is None


async def test_only_our_own_addresses(browser):
    a = browser()
    assert HOME in (await a.start(expect=409, origin="https://evil.example"))["error"]["message"]
    r = await a.c.post("/api/google/start", json={"purpose": "enter"}, headers={"origin": HOME, "x-console": "no"})
    assert r.status_code == 403


async def test_no_google_token_or_secret_is_kept(browser, door):
    a = browser()
    await a.start()
    assert "shh" not in "".join(door["redis"].get(k) for k in door["redis"].scan_iter("google:*"))
    assert (await a.c.get("/api/google")).json() == {"google": True}


async def test_without_settings_it_is_off(api, stack):
    url = stack["gw"][0] + "/api/google"
    assert (await api.c.get(url)).json() == {"google": False}
    r = await api.c.post(url + "/start", json={"purpose": "enter"}, headers={"x-console": "1", "origin": HOME})
    assert r.status_code == 404


async def test_deleting_an_account_removes_everything_of_it(browser):
    a, b = browser(), browser()
    await a.google(mail("leaver"))
    own = (await a("GET", "/me"))["id"]
    token = (await a("POST", "/invites", {"role": "viewer"}))["token"]
    await b.google(mail("stays"), "join", {"invitation": token})
    assert "only owner" in (await a("DELETE", "/account", expect=409))["error"]["message"]
    await b("DELETE", "/account")  # a viewer may always go
    await b("GET", "/me", expect=401)
    await a("DELETE", "/account")
    await a("GET", "/me", expect=401)
    assert await a.google(mail("leaver")) == "/console"  # a fresh start
    assert (await a("GET", "/me"))["id"] != own


async def test_a_guest_has_no_account_to_delete(browser):
    a = browser()
    await a("POST", "/guest")
    await a("DELETE", "/account", expect=409)


async def test_google_fills_in_the_name_only_once(browser):
    a = browser()
    await a.google(mail("named"), name="  Asha Rao ", picture="http://127.0.0.1/photo")
    me = await a("GET", "/account")
    assert me["name"] == "Asha Rao" and me["photo"] is None
    await a("PUT", "/account/profile", {"name": ""})
    await a.google(mail("named"), name="Asha Rao")
    assert (await a("GET", "/account"))["name"] == ""  # what the person removed stays away
