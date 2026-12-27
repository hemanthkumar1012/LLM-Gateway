"""The host sees every account. Nobody else does, whatever they try."""
import pytest

from test_google import RUN, browser, door, mail  # noqa: F401  (fixtures)
from workspaces.host import is_host, plain

HOST = f"thehost-{RUN}@gmail.com"  # the server knows it with a dot
PATHS = ("/host/summary", "/host/customers", "/host/customers/x", "/host/customers/x/photo")


def test_addresses(monkeypatch):
    assert plain(" A.b@Gmail.com ") == "ab@gmail.com" and plain("a.b@example.com") == "a.b@example.com"
    assert not is_host("me@example.com")  # not set: nobody is
    monkeypatch.setenv("HOST_EMAILS", "me@example.com, ")
    assert is_host("ME@example.com") and not is_host("") and not is_host(None) and not is_host("me@example.com.evil.com")


async def test_the_host_sees_every_customer(browser):  # noqa: F811
    asha, ben, host = browser(), browser(), browser()
    await asha.google(mail("h-asha"))
    await asha("PUT", "/account/profile", {"name": "Asha 100%", "city": "Tirupati"})
    ben_account = {"email": mail("h-ben"), "password": "correct horse"}
    await ben("POST", "/register", {**ben_account, "name": "Ben"})
    await host.google(HOST)
    assert (await host("GET", "/me"))["host"] is True and (await asha("GET", "/me"))["host"] is False

    numbers = await host("GET", "/host/summary")
    assert numbers["customers"] >= 3 and numbers["new_7d"] >= 3 and sum(d["joined"] for d in numbers["days"]) >= 3
    everyone = await host("GET", f"/host/customers?search={RUN}")
    known = {c["email"]: c for c in everyone["customers"]}
    assert known[HOST]["host"] and not known[mail("h-asha")]["host"]
    assert known[mail("h-asha")]["google"] and not known[mail("h-ben")]["google"]
    found = await host("GET", "/host/customers?search=ASHA 100%25")
    assert [c["email"] for c in found["customers"]] == [mail("h-asha")] and found["total"] == 1

    await ben("POST", "/keys", {"name": "My app", "rpm": 5, "budget_usd": 1})
    one = await host("GET", f"/host/customers/{known[mail('h-ben')]['id']}")
    assert one["details"]["name"] == "Ben" and one["places"][0]["role"] == "owner" and one["events"]
    assert "password" not in str(one) and "scrypt" not in str(one) and "gw_" not in str(one)
    await host("GET", "/host/customers/nobody", expect=404)


@pytest.mark.parametrize("path", PATHS)
async def test_nobody_else_gets_in(browser, path):  # noqa: F811
    stranger, guest, customer = browser(), browser(), browser()
    await stranger("GET", path, expect=401)
    await guest("POST", "/guest")
    await guest("GET", path, expect=404)
    await customer.google(mail("h-customer"))
    await customer("GET", path, expect=404)


async def test_typing_the_hosts_address_is_not_enough(browser):  # noqa: F811
    thief = browser()
    address = f"the.ho.st-{RUN}@gmail.com"
    assert (await thief("POST", "/register", {"email": address, "password": "correct horse"}))["host"] is False
    await thief("GET", "/host/customers", expect=404)
    assert await thief.google(mail("h-thief"), purpose="keep") == "/console/account#google=connected"  # his own Google does not help
    assert (await thief("GET", "/me"))["host"] is False
    await thief("GET", "/host/customers", expect=404)


async def test_a_recruiter_looks_around_and_is_counted(browser):  # noqa: F811
    one, two, host = browser(), browser(), browser()
    await host.google(HOST)
    before = (await host("GET", "/host/summary"))["recruiters_7d"]
    first, second = await one("POST", "/recruiter"), await two("POST", "/recruiter")
    assert first["recruiter"] and first["email"] is None and first["host"] is False and first["id"] != second["id"]
    assert (await one("GET", "/me"))["recruiter"] is True
    await one("GET", "/host/customers", expect=404)
    assert (await host("GET", "/host/summary"))["recruiters_7d"] == before + 2
    guest = await browser()("POST", "/guest")
    assert guest["recruiter"] is False


async def test_the_host_deletes_an_account(browser):  # noqa: F811
    host, gone, friend, looker = browser(), browser(), browser(), browser()
    await host.google(HOST)
    await gone.google(mail("d-gone"))
    shared = (await gone("GET", "/me"))["id"]
    for b, role in ((looker, "viewer"), (friend, "editor")):
        token = (await gone("POST", "/invites", {"role": role}))["token"]
        await b("POST", "/join", {"token": token, "new": True, "email": mail(f"d-{role}"), "password": "correct horse"})
    known = {c["email"]: c["id"] for c in (await host("GET", f"/host/customers?search={RUN}"))["customers"]}
    await friend("DELETE", f"/host/customers/{known[mail('d-gone')]}", expect=404)  # only the host may
    await host("DELETE", f"/host/customers/{known[HOST]}", expect=409)
    await host("DELETE", f"/host/customers/{known[mail('d-gone')]}")
    await gone("GET", "/me", expect=401)
    after = await friend("GET", "/me")
    assert after["id"] == shared and after["role"] == "owner" and (await looker("GET", "/me"))["role"] == "viewer"
    await host("DELETE", f"/host/customers/{known[mail('d-gone')]}", expect=404)
    await host("DELETE", f"/host/customers/{known[mail('d-viewer')]}")
    assert (await friend("GET", "/members"))["members"][0]["email"] == mail("d-editor")
