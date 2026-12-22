"""Tool calls and JSON answers: translation for each provider, checks, and switching in between."""
import json

import pytest

from gateway import providers
from gateway.privacy import Masker
from gateway.providers import ProviderError
from gateway.requests import ChatRequest
from gateway.structured import BadSchema, Checker, compile_schema, read_json
from tests.test_providers import client, target

ORDER = {"type": "function", "function": {"name": "get_order", "description": "Look up an order", "parameters": {
    "type": "object", "properties": {"order_id": {"type": "string"}, "email": {"type": "string"}}, "required": ["order_id"]}}}
FORM = {"type": "json_schema", "json_schema": {"name": "ticket", "schema": {"type": "object", "properties": {
    "order_id": {"type": "string"}, "urgent": {"type": "boolean"}}, "required": ["order_id", "urgent"]}}}


def step(*ids):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": i, "type": "function", "function": {"name": "get_order", "arguments": '{"order_id": "1042"}'}} for i in ids]}


HISTORY = [{"role": "user", "content": "where is order 1042?"}, step("a", "b!"),
           {"role": "tool", "tool_call_id": "b!", "content": "late"}, {"role": "tool", "tool_call_id": "a", "content": '{"state": "sent"}'}]
REQ = {"messages": HISTORY, "max_tokens": 50, "tools": [ORDER], "tool_choice": "required"}


async def sent(kind, req, reply):
    seen = []
    out = await providers.complete(client(200, reply, seen), target(kind), req)
    return json.loads(seen[0].content), out


async def test_gemini_translation():
    reply = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
        {"functionCall": {"name": "get_order", "args": {"order_id": "7"}}, "thoughtSignature": "sig"},
        {"functionCall": {"name": "get_order", "args": {"order_id": "8"}}}]}}]}
    body, out = await sent("gemini", {**REQ, "signatures": {}}, reply)
    asked, results = body["contents"][1], body["contents"][2]
    assert [p.get("thoughtSignature") for p in asked["parts"]] == ["skip_thought_signature_validator", None]
    assert [p["functionResponse"]["response"] for p in results["parts"]] == [{"state": "sent"}, {"result": "late"}]  # order of the calls
    assert body["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"]["required"] == ["order_id"]
    assert body["toolConfig"]["functionCallingConfig"] == {"mode": "ANY"}
    assert out.finish == "tool_calls" and [c["signature"] for c in out.tool_calls] == ["sig", None]
    assert len({c["id"] for c in out.tool_calls}) == 2
    body, _ = await sent("gemini", {**REQ, "signatures": {"a": "real"}}, reply)
    assert body["contents"][1]["parts"][0]["thoughtSignature"] == "real"


async def test_anthropic_translation():
    reply = {"type": "message", "stop_reason": "tool_use", "usage": {"input_tokens": 1, "output_tokens": 2},
             "content": [{"type": "tool_use", "id": "x", "name": "get_order", "input": {"order_id": "7"}}]}
    body, out = await sent("anthropic", REQ, reply)
    assert [b["tool_use_id"] for b in body["messages"][2]["content"]] == ["a", "b_"]
    assert body["messages"][1]["content"][1] == {"type": "tool_use", "id": "b_", "name": "get_order", "input": {"order_id": "1042"}}
    assert "tool_choice" not in body and "must call" in body["system"]
    assert out.tool_calls[0]["arguments"] == '{"order_id": "7"}' and out.finish == "tool_calls"
    body, _ = await sent("anthropic", {"messages": HISTORY[:1], "max_tokens": 5, "response_format": FORM}, reply)
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False


async def test_anthropic_stream_puts_the_pieces_together():
    events = [{"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "x", "name": "get_order"}},
              {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '{"order'}},
              {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '_id": "9"}'}},
              {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 4}}]
    sse = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    got = [c async for c in providers.stream(client(200, sse), target("anthropic"), REQ)]
    assert got[-1].tool_calls == [{"id": "x", "name": "get_order", "arguments": '{"order_id": "9"}', "signature": None}]


async def test_a_refused_schema_is_tried_elsewhere():
    with pytest.raises(ProviderError) as e:
        await providers.complete(client(400, "unsupported keyword"), target("openai"), REQ)
    assert e.value.failover and e.value.healthy


@pytest.mark.parametrize("schema", [
    {"type": "nonsense"},
    {"type": "object", "patternProperties": {"(a+)+$": {}}},
    {"type": "string", "description": "x" * 70_000},
])
def test_bad_schemas_are_refused(schema):
    with pytest.raises(BadSchema):
        compile_schema(schema)


def test_hostile_schemas_cannot_hang_the_server():
    assert compile_schema({"type": "string", "pattern": "^(a+)+$"})("a" * 40 + "!") is None
    bomb = {"$ref": "#/$defs/x0", "$defs": {f"x{i}": {"allOf": [{"$ref": f"#/$defs/x{i + 1}"}] * 2} for i in range(40)} | {"x40": {}}}
    assert "could not be checked" in compile_schema(bomb)(1)
    assert "could not be used" in compile_schema({"$ref": "http://169.254.169.254/latest"})(1)


def test_json_is_unwrapped():
    assert read_json('```json\n{"a": 1}\n```') == read_json('Here you are: {"a": 1}. Bye') == {"a": 1}


def test_masking_keeps_json_valid():
    m = Masker()
    hidden = m.hide([{"role": "user", "content": "hi"}, {"role": "tool", "tool_call_id": "a", "content":
                     '{"phone": 9876543210, "mail": "ravi@x.in", "n": 3}'}])
    value = json.loads(hidden[-1]["content"])
    assert value == {"phone": "[PHONE_1]", "mail": "[EMAIL_1]", "n": 3}
    assert json.loads(m.restore_json('{"to": "[EMAIL_1]"}')) == {"to": "ravi@x.in"}


@pytest.mark.parametrize("messages", [
    HISTORY[:2],                                     # a call without a result
    [HISTORY[0], HISTORY[2]],                        # a result without a call
    [HISTORY[0], {"role": "user", "content": "x", "tool_call_id": "a"}],
])
def test_broken_conversations_are_refused(messages):
    with pytest.raises(ValueError):
        ChatRequest(model="m", messages=messages)


# ---- through two real gateways
@pytest.mark.parametrize("streaming", [False, True])
async def test_full_tool_conversation_survives_a_provider_change(api, streaming):
    async def ask(messages):
        r = await api.ask("masked", messages=messages, tools=[ORDER], stream=streaming)
        assert r.status_code == 200, r.text
        if not streaming:
            return r.json()["choices"][0]
        parts = [json.loads(x[6:]) for x in r.text.split("\n\n") if x.startswith("data: {")]
        message = {"content": "".join(p["choices"][0]["delta"].get("content") or "" for p in parts if p["choices"])}
        for p in parts:
            if p["choices"] and (calls := p["choices"][0]["delta"].get("tool_calls")):
                message["tool_calls"] = [{k: v for k, v in c.items() if k != "index"} for c in calls]
        return {"message": message, "finish_reason": next(p["choices"][0]["finish_reason"] for p in reversed(parts) if p["choices"])}

    question = {"role": "user", "content": "Find order 1042 for ravi@example.in"}
    first = await ask([question])
    call = first["message"]["tool_calls"][0]
    assert first["finish_reason"] == "tool_calls"
    assert json.loads(call["function"]["arguments"]) == {"order_id": "1042", "email": "ravi@example.in"}  # real address is back
    assert "ravi" not in json.dumps((await api.c.get(f"{api.stack['sim']}/alpha/last")).json())
    await api.sim("alpha", mode="error")
    second = await ask([question, {"role": "assistant", "content": None, "tool_calls": [call]},
                        {"role": "tool", "tool_call_id": call["id"], "content": '{"mail": "ravi@example.in", "state": "sent"}'}])
    assert "ravi@example.in" in second["message"]["content"]
    received = (await api.c.get(f"{api.stack['sim']}/beta/last")).json()
    assert received["messages"][-2]["tool_calls"][0]["id"] == call["id"] and "ravi" not in json.dumps(received)


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("shape", [{"tools": [ORDER]}, {"response_format": FORM}])
async def test_broken_output_moves_to_the_next_line_and_is_paid_for(api, shape, streaming):
    await api.sim("alpha", mode="badjson")
    before = (await api.status())[1]["big"]["spent_usd"]
    r = await api.ask(messages=[{"role": "user", "content": "order 1042"}], stream=streaming, **shape)
    assert r.status_code == 200 and r.headers["x-gateway-path"] == "alpha/a=broken_output, beta/b=ok"
    for _ in range(30):
        breakers, teams = await api.status()
        if teams["big"]["spent_usd"] > before and not teams["big"]["held_usd"]:
            break
    assert teams["big"]["spent_usd"] > before + 0.001  # alpha's useless answer cost real money
    assert breakers["alpha/a"] == "closed"  # it is healthy, so ordinary questions still go there


async def test_json_answer_fits_or_fails_clearly(api):
    ok = await api.ask(messages=[{"role": "user", "content": "order 1042"}], response_format=FORM)
    assert json.loads(ok.json()["choices"][0]["message"]["content"]) == {"order_id": "1042", "urgent": True}
    for name in ("alpha", "beta"):
        await api.sim(name, mode="badjson")
    bad = await api.ask(messages=[{"role": "user", "content": "order 1042"}], response_format=FORM)
    assert bad.status_code == 502 and bad.json()["error"]["code"] == "broken_output"
