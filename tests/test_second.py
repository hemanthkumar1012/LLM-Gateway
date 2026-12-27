"""Two-step sign-in: the codes themselves, every way in, and the ways around it that must stay closed."""
import base64
import time

import pytest

from test_google import RUN, browser, door, mail  # noqa: F401  (fixtures)
from test_team import account, with_account
from test_workspaces import open_console  # noqa: F401
from workspaces import second
from workspaces.common import Problem
from workspaces.people import open_guest


def now():
    return int(time.time()) // second.STEP_S


async def switch_on(me):
    """Returns the secret and the spare codes. It uses the code of the step before, so that the current one is still fresh."""
    secret = (await me("POST", "/account/second/start"))["secret"]
    return secret, (await me("POST", "/account/second/confirm", {"code": second.code_at(secret, now() - 1)}))["codes"]


async def first_step(me):
    r = await me.c.post("/api/login", json={k: me.account[k] for k in ("email", "password")})
    assert r.status_code == 200 and r.json() == {"second_step": True} and "workspace" not in r.cookies
    me.c.cookies.delete("workspace")
    return r.cookies["second_step"]


def test_the_codes_are_those_of_the_standard():
    secret = base64.b32encode(b"12345678901234567890").decode()  # RFC 6238, appendix B, last six digits
    for seconds, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")):
        assert second.code_at(secret, seconds // 30) == code


async def test_a_password_alone_is_no_longer_enough(open_console):
    me = await with_account(open_console, "s-login")
    assert (await me("GET", "/me"))["second_step"] is False
    secret, codes = await switch_on(me)
    assert (await me("GET", "/me"))["second_step"] is True and len(set(codes)) == second.CODES
    assert await me("GET", "/account/second") == {"on": True, "spare_codes": 10}
    await first_step(me)
    await me("GET", "/me", expect=401)
    await me("POST", "/second", {"code": "000000"}, expect=401)
    code = second.code_at(secret, now())
    assert (await me("POST", "/second", {"code": f"{code[:3]} {code[3:]}"}))["email"] == me.account["email"]
    assert (await me("GET", "/me"))["role"] == "owner"
    await me("POST", "/second", {"code": code}, expect=410)  # the ticket is gone
    await first_step(me)
    await me("POST", "/second", {"code": code}, expect=401)  # somebody who saw the code cannot use it again
    await me("POST", "/second", {"code": codes[0].upper()})  # the phone is lost
    await first_step(me)
    await me("POST", "/second", {"code": codes[0]}, expect=401)
    assert (await me("POST", "/second", {"code": codes[1]}))["second_step"] is True
    assert (await me("GET", "/account/second"))["spare_codes"] == 8


async def test_guessing_stops(open_console, stack):
    me = await with_account(open_console, "s-guess")
    secret, codes = await switch_on(me)
    for i in range(second.TRIES_AN_HOUR // second.TRIES):
        await first_step(me)
        for _ in range(second.TRIES):
            me.c.headers["x-forwarded-for"] = f"10.9.{i}.{_}"  # another address each time does not help
            await me("POST", "/second", {"code": "111111"}, expect=401)
        await me("POST", "/second", {"code": codes[0]}, expect=410)  # five tries for one ticket, then even a good code is too late
        stack["redis"].delete(*stack["redis"].keys("tries:login:*"))
    await first_step(me)
    await me("POST", "/second", {"code": codes[0]}, expect=429)


async def test_switching_it_on_and_off(open_console):
    me = await with_account(open_console, "s-switch")
    other = await open_console(guest=False)
    await other("POST", "/login", me.account)
    await me("POST", "/account/second/confirm", {"code": "123456"}, expect=409)
    await me("POST", "/account/second/start")
    await me("POST", "/account/second/confirm", {"code": "123456"}, expect=400)
    assert (await me("GET", "/account/second"))["on"] is False
    assert (await other("GET", "/me"))["second_step"] is False  # half done changes nothing
    secret, codes = await switch_on(me)
    await other("GET", "/me", expect=401)  # signed out everywhere else
    await me("POST", "/account/second/start", expect=409)  # nobody can swap the phone without a code
    await me("POST", "/account/second/off", {"code": "123456"}, expect=400)
    await me("POST", "/account/second/off", {"code": codes[0]})
    assert (await other("POST", "/login", me.account))["second_step"] is False
    guest = await open_console()
    await guest("POST", "/account/second/start", expect=409)


async def test_an_invitation_is_no_way_around_it(open_console):
    owner, me = await with_account(open_console, "s-owner"), await with_account(open_console, "s-guest")
    secret, codes = await switch_on(me)
    token = (await owner("POST", "/invites", {"role": "viewer"}))["token"]
    me.c.cookies.delete("workspace")
    assert await me("POST", "/join", {"token": token, "new": False, **me.account}) == {"second_step": True}
    await me("GET", "/me", expect=401)
    assert len((await owner("GET", "/members"))["members"]) == 1  # not a member yet
    assert (await me("POST", "/second", {"code": codes[0]}))["role"] == "viewer"
    assert (await me("POST", "/account/second/off", {"code": codes[1]})) == {"ok": True}  # a viewer still owns his account


async def test_google_asks_for_the_code_too(browser):  # noqa: F811
    me = browser()
    await me.google(mail("s-google"))
    secret, codes = await switch_on(me)
    me.c.cookies.delete("workspace")
    assert await me.google(mail("s-google")) == "/console#google=second"
    await me("GET", "/me", expect=401)
    assert (await me("POST", "/second", {"code": codes[0]}))["email"] == mail("s-google")

    guest = browser()  # built something, then remembers that there is an account
    built = (await guest("POST", "/guest"))["id"]
    assert await guest.google(mail("s-google"), purpose="keep") == "/console#google=second"
    assert (await guest("GET", "/me"))["email"] is None
    assert (await guest("POST", "/second", {"code": codes[1]}))["id"] == built
    assert (await guest("GET", "/me"))["email"] == mail("s-google")


async def test_the_secret_is_sealed_and_goes_with_the_account(open_console):
    me = await with_account(open_console, "s-gone")
    await switch_on(me)
    await me("DELETE", "/account")
    again = await open_console(guest=False)
    assert (await again("POST", "/register", account("s-gone")))["second_step"] is False


async def test_a_server_can_refuse_guests(monkeypatch):
    monkeypatch.setenv("GUESTS", "no")
    with pytest.raises(Problem) as refused:
        await open_guest(None, None, None)
    assert refused.value.status == 403
