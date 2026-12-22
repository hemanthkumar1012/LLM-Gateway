import json

import pytest


async def run(api, key="big", **body):
    r = await api.c.post(api.stack["gw"][0] + "/demo/agent", headers={"authorization": f"Bearer {key}"},
                         json={"complaint": "My order is five days late", **body})
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


def finished(events):
    return [e for e in events if e["status"] == "finished"]


async def test_agent_rewrites_until_the_check_passes(api):
    events = await run(api)
    assert [e["step"] for e in finished(events)] == ["plan", "write", "check", "write", "check"]
    assert events[-1] == {"status": "done"}
    assert "6 pm tomorrow" in finished(events)[3]["text"]


async def test_agent_finishes_when_a_provider_dies_halfway(api):
    events = await run(api, route="hedged", break_provider=True)
    paths = [e["path"] for e in finished(events)]
    assert paths[0] == "alpha/a=ok" and events[-1] == {"status": "done"}
    assert all(p.endswith("beta/b=ok") for p in paths[1:])
    assert (await api.sim("beta"))["calls"] == 4
    state = (await api.c.get(api.stack["sim"] + "/control")).json()
    assert state["alpha"]["mode"] == "ok"  # the demo cleans up after itself


@pytest.mark.parametrize("key,mode,text", [("wrong", "ok", "unknown gateway key"),
                                           ("big", "error", "no provider could answer")])
async def test_agent_reports_failure(api, key, mode, text):
    for name in ("alpha", "beta"):
        await api.sim(name, mode=mode)
    assert (await run(api, key=key))[-1] == {"status": "failed", "text": text}
