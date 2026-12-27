import asyncio
import json

import pytest

from agent.graph import find_mistakes, read_order_id
from agent.shop import refund_for, search_policies, ORDERS

LATE = "Order 1042 is still not here and nobody answers the phone"


class Chat:
    def __init__(self, api, key="big", route="hedged"):
        self.api, self.key, self.route, self.id = api, key, route, None

    async def post(self, path, **body):
        r = await self.api.c.post(self.api.stack["gw"][0] + path, headers={"authorization": f"Bearer {self.key}"},
                                  json={"route": self.route, **body})
        if r.status_code != 200:
            return r
        events = [json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: ")]
        self.id = events[0]["id"]
        return events[1:]

    async def say(self, message, **body):
        return await self.post("/demo/agent", message=message, conversation=self.id, **body)

    async def decide(self, approved, note=""):
        return await self.post("/demo/agent/decision", conversation=self.id, approved=approved, note=note)


def steps(events):
    return [e["step"] for e in events if e["status"] == "finished"]


async def test_refund_waits_for_a_person_and_then_goes_out(api):
    chat = Chat(api)
    events = await chat.say(LATE)
    assert steps(events) == ["read", "look_up", "write", "check", "write", "check"]
    assert events[-1]["status"] == "waiting" and events[-1]["refund"] == 150
    events = await chat.decide(True)
    assert steps(events) == ["send"] and "Rs 150" in events[0]["reply"] and events[-1] == {"status": "done"}
    assert (await chat.decide(True)).status_code == 409  # a decision counts once


async def test_refused_refund_is_not_in_the_reply(api):
    chat = Chat(api)
    await chat.say(LATE)
    events = await chat.decide(False, "He already got one last week.")
    assert steps(events)[-1] == "send" and "Rs" not in events[-2]["reply"] and events[-2]["refund"] == 0


async def test_remembers_the_order_in_the_next_message(api):
    chat = Chat(api)
    first = await chat.say("Hello, my parcel has a problem")
    assert "order number" in first[-2]["reply"]
    await chat.say("It is 1077")
    await chat.decide(True)
    later = await chat.say("When do I get the money?")
    assert next(e for e in later if e.get("step") == "look_up")["order"]["id"] == "1077"


async def test_conversations_are_private_to_a_key(api):
    chat = Chat(api)
    await chat.say(LATE)
    other = Chat(api, key="small")
    other.id = chat.id
    assert (await other.decide(True)).status_code == 409


async def test_finishes_when_a_provider_dies_halfway(api):
    events = await Chat(api).say(LATE, break_provider=True)
    paths = [e["path"] for e in events if e.get("path")]
    assert paths[0] == "alpha/a=ok" and all(p.endswith("beta/b=ok") for p in paths[1:]) and len(paths) == 5
    assert (await api.c.get(api.stack["sim"] + "/control")).json()["alpha"]["mode"] == "ok"


async def test_reports_failure(api):
    assert (await Chat(api, key="wrong").say(LATE))[-1] == {"status": "failed", "text": "unknown gateway key"}
    for name in ("alpha", "beta"):
        await api.sim(name, mode="error")
    assert (await Chat(api).say(LATE))[-1]["text"] == "no provider could answer"


@pytest.mark.parametrize("answer,message,expected", [
    ('```json\n{"order_id": "1042"}\n```', "where is 1042", "1042"),
    ('{"order_id": "1077"}', "where is 1042", None),     # the customer never wrote 1077
    ('{"order_id": "9999"}', "where is 9999", None),     # no such order
    ("I think it is 1042", "where is 1042", None),
    ('{"order_id": null}', "hello", None),
])
def test_order_number_must_be_real(answer, message, expected):
    assert read_order_id(answer, message, None) == expected


@pytest.mark.parametrize("draft,found", [
    ("You get Rs 150. [late-delivery]", None),
    ("You get Rs 1,500.", "not in the facts"),
    ("You get Rs 150. [vip-club]", "was not given"),
    ("We are sorry.", "does not mention the refund"),
])
def test_wrong_amounts_and_invented_policies_are_caught(draft, found):
    state = {"draft": draft, "order_id": "1042", "refund": 150, "policies": ["late-delivery"]}
    mistake = find_mistakes(state)
    assert mistake is None if found is None else found in mistake


def test_search_and_refund_rule():
    assert search_policies("my order is five days late")[0] == "late-delivery"
    assert search_policies("the bottle arrived broken")[0] == "damaged-item"
    assert search_policies("can I return the shoes")[0] == "returns"
    assert search_policies("xyz") == []
    assert [refund_for(o)[0] for o in ORDERS.values()] == [150, 799, 0]


async def test_a_slow_step_sends_signs_of_life():
    from agent.api import with_pulse

    async def slow():
        yield 1
        await asyncio.sleep(.25)
        yield 2
        raise ValueError("broken")
    seen = []
    try:
        async for part in with_pulse(slow(), every=.1):
            seen.append(part)
    except ValueError:
        seen.append("error")
    assert seen[0] == 1 and None in seen and seen[-2:] == [2, "error"]


async def test_the_customer_does_not_see_policy_tags(api):
    chat = Chat(api)
    events = await chat.say(LATE)
    assert "[late-delivery]" in events[-1]["draft"]
    assert "[" not in (await chat.decide(True))[0]["reply"]
