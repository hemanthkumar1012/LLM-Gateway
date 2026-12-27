"""The host hears about new accounts and sign-ins, once each, and nobody else can read or change that."""
import asyncio
import time

from test_google import PretendGoogle, browser, door, mail  # noqa: F401  (fixtures)
from test_host import HOST


async def mails(n):
    for _ in range(50):
        if len(PretendGoogle.mails) >= n:
            break
        await asyncio.sleep(.05)
    await asyncio.sleep(.2)  # one too many would arrive now
    assert len(PretendGoogle.mails) == n, [m["subject"] for m in PretendGoogle.mails]
    return PretendGoogle.mails[-1] if n else None


async def test_new_accounts_and_sign_ins(browser, door):  # noqa: F811
    PretendGoogle.mails.clear()
    host, asha, ben = browser(), browser(), browser()
    await host.google(HOST)
    await mails(0)  # the host's own sign-in is no news
    who = {"email": mail("n-asha"), "password": "correct horse"}
    await asha("POST", "/register", {**who, "name": "Asha\nBcc: x@example.com"}, expect=200)
    m = await mails(1)
    assert m["subject"] == "New account: Asha Bcc: x@example.com" and "\n" not in m["subject"]
    assert m["key"] == "Bearer re_test" and mail("n-asha") in m["text"] and "not confirmed" in m["text"] and "correct horse" not in str(m)
    await asha("POST", "/login", who)  # within ten minutes: no second mail
    await mails(1)
    door["redis"].delete(*door["redis"].keys("mail:in:*"))
    await asha("POST", "/login", who)
    assert (await mails(2))["subject"].startswith("Signed in: Asha")
    await asha.c.post("/api/login", json={**who, "password": "wrong password"})
    await mails(2)
    await ben.google(mail("n-ben"))
    m = await mails(3)
    assert m["subject"].startswith("New account: ") and "not confirmed" not in m["text"]
    await ben("POST", "/members/ask-for-business")
    assert (await mails(4))["subject"].startswith("Wants Business: ")


async def test_the_host_chooses_and_tests(browser, door):  # noqa: F811
    PretendGoogle.mails.clear()
    host, other = browser(), browser()
    await host.google(HOST)
    assert (await host("GET", "/host/mail"))["ready"] is True
    off = {"accounts": False, "logins": False, "plans": False}
    assert (await host("PUT", "/host/mail", off))["logins"] is False
    await other.google(mail("n-quiet"))
    await mails(0)
    await host("PUT", "/host/mail", {k: True for k in off})
    await host("POST", "/host/mail/test")
    assert (await mails(1))["subject"] == "Test from LLM Gateway"
    door["redis"].delete("mail:test")
    PretendGoogle.mail_answer = (403, {"message": "API key is invalid"})
    r = await host.c.post("/api/host/mail/test")
    PretendGoogle.mail_answer = (200, {"id": "1"})
    assert r.status_code == 502 and "API key is invalid" in r.json()["error"]["message"]
    for method, path, body in (("GET", "", None), ("PUT", "", off), ("POST", "/test", None)):
        await other(method, f"/host/mail{path}", body, expect=404)


async def test_the_daily_limit(browser, door):  # noqa: F811
    from workspaces import notify
    PretendGoogle.mails.clear()
    a, b = browser(), browser()
    door["redis"].set(f"mail:day:{time.strftime('%Y-%m-%d', time.gmtime())}", notify.A_DAY - 1)
    await a.google(mail("n-last"))
    assert "last mail for today" in (await mails(1))["text"]
    await b.google(mail("n-over"))
    await mails(1)
