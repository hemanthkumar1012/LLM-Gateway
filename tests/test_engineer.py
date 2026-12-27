"""The AI engineer and replays, against real gateways and simulated providers."""
import asyncio

from tests.test_workspaces import open_console, saved  # noqa: F401


async def until(me, path, *states):
    for _ in range(150):
        x = await me("GET", path)
        if x["state"] in states:
            return x
        await asyncio.sleep(0.1)
    raise AssertionError((x["state"], x.get("steps")))


async def investigate(me, *states, **body):
    return await until(me, f"/incidents/{(await me('POST', '/incidents', body))['id']}", *states)


async def quiet(me):
    """Wait until an investigation that started by itself is over."""
    for _ in range(100):
        if not any(i["state"] == "working" for i in (await me("GET", "/incidents"))["incidents"]):
            return
        await asyncio.sleep(0.1)


async def order(me):
    names = {p["id"]: p["name"] for p in (await me("GET", "/providers"))["providers"]}
    return [names[t["provider_id"]] for t in (await me("GET", "/routes"))[0]["targets"]]


async def test_healthy_gateway_needs_no_fix(open_console):
    i = await investigate(await open_console(), "healthy")
    assert i["action"] is None and all(t["ok"] for t in i["steps"][1]["tests"])


async def test_outage_from_alarm_to_recovery(open_console):
    me = await open_console()
    key = await me.key()
    await me("PUT", "/lab/alpha", {"mode": "error"})
    for _ in range(8):
        assert (await me.chat(key)).status_code == 200
    for _ in range(100):  # nobody asked: the closed line started it
        found = (await me("GET", "/incidents"))["incidents"]
        if found and found[0]["state"] == "waiting":
            break
        await asyncio.sleep(0.1)
    i, = found
    assert i["action"] == "Put Gemini 3.5 Flash-Lite/simulated first on main and Gemini 3.8 Flash/simulated last" and i["by"] == "rules"
    assert await order(me) == ["Gemini 3.8 Flash", "Gemini 3.5 Flash-Lite", "Llama 3.2"]  # nothing changes before the yes
    await me("POST", f"/incidents/{i['id']}/decision", {"yes": True})
    await me("POST", f"/incidents/{i['id']}/decision", {"yes": True}, expect=409)
    i = await until(me, f"/incidents/{i['id']}", "fixed")
    assert await order(me) == ["Gemini 3.5 Flash-Lite", "Llama 3.2", "Gemini 3.8 Flash"]
    assert (await me.chat(key)).headers["x-gateway-path"] == "Gemini 3.5 Flash-Lite/simulated=ok"
    await me("PUT", "/lab/alpha", {"mode": "ok"})
    back = await investigate(me, "waiting")
    assert back["action"] == "Restore the old order of main"
    await me("POST", f"/incidents/{back['id']}/decision", {"yes": True})
    await until(me, f"/incidents/{back['id']}", "fixed")
    assert await order(me) == ["Gemini 3.8 Flash", "Gemini 3.5 Flash-Lite", "Llama 3.2"]


async def test_a_fix_that_does_not_help_is_undone(open_console):
    me = await open_console()
    await me("PUT", "/lab/alpha", {"mode": "error"})
    i = await investigate(me, "waiting")
    for slot in ("beta", "gamma"):  # things got worse while the person was thinking
        await me("PUT", f"/lab/{slot}", {"mode": "error"})
    await me("POST", f"/incidents/{i['id']}/decision", {"yes": True})
    i = await until(me, f"/incidents/{i['id']}", "undone")
    assert await order(me) == ["Gemini 3.8 Flash", "Gemini 3.5 Flash-Lite", "Llama 3.2"]
    await quiet(me)
    assert (await investigate(me, "dismissed"))["title"] == "No line of main answers"


async def test_no_means_no_and_old_plans_do_not_overwrite(open_console):
    me = await open_console()
    await me("PUT", "/lab/alpha", {"mode": "error"})
    i = await investigate(me, "waiting")
    await me("POST", f"/incidents/{i['id']}/decision", {"yes": False})
    i = await investigate(me, "waiting")
    route = (await me("GET", "/routes"))[0]
    form = {k: route[k] for k in ("name", "hedge", "cache", "learn")}
    await me("PUT", f"/routes/{route['id']}", {**form, "targets": route["targets"][::-1]})
    await me("POST", f"/incidents/{i['id']}/decision", {"yes": True})
    i = await until(me, f"/incidents/{i['id']}", "dismissed")
    assert "already changed" in i["steps"][-1]["text"] and await order(me) == ["Llama 3.2", "Gemini 3.5 Flash-Lite", "Gemini 3.8 Flash"]


async def test_a_small_key_is_not_blamed_on_a_provider(open_console):
    me = await open_console()
    key = await me.key(rpm=2)
    codes = [(await me.chat(key)).status_code for _ in range(9)]
    assert codes.count(429) >= 5
    await saved(me, 9)
    i = await investigate(me, "waiting")
    assert i["action"] == "Allow 4 requests a minute for app"
    await me("POST", f"/incidents/{i['id']}/decision", {"yes": True})
    await until(me, f"/incidents/{i['id']}", "fixed")
    assert (await me("GET", "/keys"))[0]["rpm"] == 4
    await me("POST", f"/incidents/{i['id']}/undo")
    assert (await me("GET", "/keys"))[0]["rpm"] == 2


async def test_a_model_can_reason_but_only_choose_from_the_list(open_console):
    """The simulated model answers through the gateway in the real format, so the whole path is used."""
    me = await open_console()
    await me("PUT", "/lab/alpha", {"mode": "error"})
    i = await investigate(me, "waiting", brain="main")
    assert i["by"] == "Gemini 3.5 Flash-Lite/simulated" and i["action"] == "Put Gemini 3.5 Flash-Lite/simulated first on main and Gemini 3.8 Flash/simulated last"
    stranger = await open_console()
    await stranger("GET", f"/incidents/{i['id']}", expect=404)
    await stranger("POST", f"/incidents/{i['id']}/decision", {"yes": True}, expect=404)


async def replay(me, target, **body):
    r = await me("POST", "/replays", {"route": "main", "target": target, "source": "samples", "judge": "main", **body})
    return await until(me, f"/replays/{r['id']}", "done", "stopped")


async def test_replay_finds_the_weaker_model(open_console):
    me = await open_console()
    alpha, beta, gamma = (await me("GET", "/routes"))[0]["targets"]
    weak = await replay(me, gamma, count=12)
    s = weak["summary"]
    assert weak["state"] == "done" and s["done"] == s["judged"] == 12 and s["worse"] >= 1 and s["better"] == 0
    assert all("Sorry" in r["new"] for r in weak["results"] if r["verdict"] == "worse")
    same = await replay(me, beta, count=6)
    assert same["summary"]["equal"] == 6 and same["summary"]["new_usd"] < same["summary"]["old_usd"]
    cheap = await replay(me, beta, count=12, max_usd=0.000001)
    assert cheap["state"] == "stopped" and "cost limit" in cheap["why"] and cheap["summary"]["done"] < 12
    assert await me("GET", "/requests") == []  # replays do not disturb the log


async def test_replay_of_kept_requests_keeps_data_hidden(open_console):
    me = await open_console()
    beta = (await me("GET", "/routes"))[0]["targets"][1]
    await me("POST", "/replays", {"route": "main", "target": beta, "source": "history"}, expect=409)
    await me("PUT", "/settings", {"name": "Mine", "keep_text": True})
    key = await me.key()
    for i in range(6):
        await me.chat(key, text=f"question {i} from ravi@example.in")
    await saved(me, 6)
    assert (await me("GET", "/replays/material/main"))["kept"] == 6
    done = await replay(me, beta, source="history")
    assert done["summary"]["equal"] == 6 and "ravi" not in str(done) and "[EMAIL_1]" in str(done)
    await me("PUT", "/settings", {"name": "Mine", "keep_text": False})
    assert (await me("GET", f"/replays/{done['id']}"))["results"] == []
    assert (await me("GET", "/replays/material/main"))["kept"] == 0


async def test_a_dead_route_does_not_hide_a_fix_for_another_one(open_console):
    me = await open_console()
    main, = await me("GET", "/routes")
    await me("POST", "/routes", {"name": "alone", "targets": main["targets"][:1]})
    key = await me.key()
    await me("PUT", "/lab/alpha", {"mode": "error"})
    for _ in range(12):
        await me.chat(key)
    for _ in range(100):
        if found := (await me("GET", "/incidents"))["incidents"]:
            break
        await asyncio.sleep(.1)
    i = await until(me, f"/incidents/{found[0]['id']}", "waiting", "dismissed", "healthy")
    assert i["state"] == "waiting" and "main" in str(i["action"])


async def test_an_unanswered_question_does_not_hide_a_new_outage(open_console, stack):
    me = await open_console()
    key = await me.key()

    async def outage(name, count):
        await me("PUT", f"/lab/{name}", {"mode": "error"})
        for _ in range(12):
            await me.chat(key)
        for _ in range(100):
            found = (await me("GET", "/incidents"))["incidents"]
            if len(found) >= count and found[0]["state"] == "waiting":
                break
            await asyncio.sleep(.1)
        return found

    first, = await outage("alpha", 1)
    stack["redis"].delete(*stack["redis"].scan_iter("incident:*"))  # as if 20 seconds went by
    await outage("beta", 2)
    second = await until(me, f"/incidents/{(await me('GET', '/incidents'))['incidents'][0]['id']}", "waiting")
    old = await until(me, f"/incidents/{first['id']}", "dismissed")
    assert first["action"] == "Put Gemini 3.5 Flash-Lite/simulated first on main and Gemini 3.8 Flash/simulated last"
    assert second["action"] == "Put Llama 3.2/simulated first on main and Gemini 3.8 Flash/simulated last"
    assert old["steps"][-1]["text"] == "A newer check replaced this suggestion."
