"""Gemini and Anthropic adapters against replies shaped like their public API documentation."""
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from gateway import providers
from gateway.config import Provider, Target
from gateway.providers import ProviderError

REQ = {"messages": [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "yo"}, {"role": "user", "content": "bye"}],
       "max_tokens": 50, "temperature": 0.2, "top_p": None, "stop": None}


def target(kind):
    return Target(Provider(kind, kind, "http://p", "secret"), "m", 1, 1)


def client(status, body, seen=None):
    """Stands in for gateway.http.Http and answers with one fixed reply."""
    class Reply:
        status_code, headers = status, {}

        async def read(self):
            return (body if isinstance(body, str) else json.dumps(body)).encode()

        async def lines(self):
            for line in (await self.read()).split(b"\n"):
                yield line

    class Fake:
        @asynccontextmanager
        async def send(self, url, headers, sent):
            if seen is not None:
                seen.append(SimpleNamespace(url=url, headers=headers, content=json.dumps(sent)))
            yield Reply()
    return Fake()


async def test_gemini_request_and_thinking_tokens():
    seen = []
    body = {"candidates": [{"content": {"parts": [{"text": "hmm", "thought": True}, {"text": "ok"}]},
                            "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 2, "thoughtsTokenCount": 30}}
    out = await providers.complete(client(200, body, seen), target("gemini"), REQ)
    assert (out.text, out.finish, out.tokens_in, out.tokens_out) == ("ok", "stop", 9, 32)
    sent = json.loads(seen[0].content)
    assert [c["role"] for c in sent["contents"]] == ["user", "model", "user"]
    assert sent["systemInstruction"]["parts"][0]["text"] == "be brief"
    assert "secret" not in str(seen[0].url) and seen[0].headers["x-goog-api-key"] == "secret"


async def test_gemini_stream():
    sse = ('data: {"candidates":[{"content":{"parts":[{"text":"a"}]}}]}\r\n\r\n'
           'data: {"candidates":[{"content":{"parts":[{"text":"b"}]},"finishReason":"STOP"}],'
           '"usageMetadata":{"promptTokenCount":3,"candidatesTokenCount":2}}\r\n\r\n')
    got = [c async for c in providers.stream(client(200, sse), target("gemini"), REQ)]
    assert "".join(c.text for c in got) == "ab" and got[-1].tokens_out == 2


@pytest.mark.parametrize("status,body,kind,failover,wait", [
    (400, '{"error":{"details":[{"reason":"API_KEY_INVALID"}]}}', "auth", True, 0),
    (400, '{"error":"bad field"}', "bad_request", False, 0),
    (429, '{"error":{"details":[{"retryDelay": "17s"}]}}', "rate_limited", True, 17),
    (503, "overloaded", "http_503", True, 0),
])
async def test_errors_are_sorted(status, body, kind, failover, wait):
    with pytest.raises(ProviderError) as e:
        await providers.complete(client(status, body), target("gemini"), REQ)
    assert (e.value.kind, e.value.failover, e.value.retry_after) == (kind, failover, wait)


async def test_anthropic_stream():
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 7}}},
              {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "hey"}},
              {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 4}},
              {"type": "message_stop"}]
    seen, sse = [], "".join(f"event: x\ndata: {json.dumps(e)}\n\n" for e in events)
    got = [c async for c in providers.stream(client(200, sse, seen), target("anthropic"), REQ)]
    assert "".join(c.text for c in got) == "hey"
    assert got[0].tokens_in == 7 and got[2].tokens_out == 4 and got[2].finish == "stop"
    assert json.loads(seen[0].content)["system"] == "be brief"
