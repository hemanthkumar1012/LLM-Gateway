"""Provider adapters. Each one only translates: build a request, read a reply, read a stream event.
The HTTP work and error sorting are shared."""
import json
import re
from dataclasses import dataclass

import httpx


class ProviderError(Exception):
    """failover=False means the request itself is wrong, so another provider will not help."""

    def __init__(self, kind, message, failover=True, retry_after=0.0):
        super().__init__(message)
        self.kind, self.message = kind, message
        self.failover, self.retry_after = failover, retry_after


@dataclass
class Chunk:
    text: str = ""
    finish: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None


class OpenAIStyle:
    """OpenAI, Ollama and anything else that speaks /chat/completions."""

    def build(self, p, model, req, stream):
        body = {"model": model, "messages": req["messages"], "stream": stream,
                p.max_tokens_field: req["max_tokens"]}
        for k in ("temperature", "top_p", "stop"):
            if req.get(k) is not None:
                body[k] = req[k]
        if stream:
            body["stream_options"] = {"include_usage": True}
        headers = {"authorization": f"Bearer {p.api_key}"} if p.api_key else {}
        return f"{p.base_url}/chat/completions", headers, body

    def read(self, d):
        usage = d.get("usage") or {}
        choice = (d.get("choices") or [{}])[0]
        part = choice.get("message") or choice.get("delta") or {}
        return Chunk(part.get("content") or "", choice.get("finish_reason"),
                     usage.get("prompt_tokens"), usage.get("completion_tokens"))


class Gemini:
    FINISH = {"STOP": "stop", "MAX_TOKENS": "length"}

    def build(self, p, model, req, stream):
        system = "\n\n".join(m["content"] for m in req["messages"] if m["role"] == "system")
        contents = [{"role": "model" if m["role"] == "assistant" else "user",
                     "parts": [{"text": m["content"]}]}
                    for m in req["messages"] if m["role"] != "system"]
        gen = {"maxOutputTokens": req["max_tokens"]}
        if req.get("temperature") is not None:
            gen["temperature"] = req["temperature"]
        if req.get("top_p") is not None:
            gen["topP"] = req["top_p"]
        if req.get("stop"):
            gen["stopSequences"] = req["stop"]
        body = {"contents": contents, "generationConfig": gen}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        verb = "streamGenerateContent?alt=sse" if stream else "generateContent"
        return (f"{p.base_url}/v1beta/models/{model}:{verb}", {"x-goog-api-key": p.api_key}, body)

    def read(self, d):
        cand = (d.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(x.get("text", "") for x in parts if not x.get("thought"))
        finish = cand.get("finishReason")
        if finish:
            finish = self.FINISH.get(finish, "content_filter")
        elif (d.get("promptFeedback") or {}).get("blockReason"):
            finish = "content_filter"
        u = d.get("usageMetadata") or {}
        out = None
        if u:  # thinking tokens are billed as output
            out = u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
        return Chunk(text, finish, u.get("promptTokenCount"), out)


class Anthropic:
    FINISH = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length",
              "refusal": "content_filter"}

    def build(self, p, model, req, stream):
        system = "\n\n".join(m["content"] for m in req["messages"] if m["role"] == "system")
        body = {"model": model, "max_tokens": req["max_tokens"], "stream": stream,
                "messages": [m for m in req["messages"] if m["role"] != "system"]}
        if system:
            body["system"] = system
        for src, dst in (("temperature", "temperature"), ("top_p", "top_p"),
                         ("stop", "stop_sequences")):
            if req.get(src) is not None:
                body[dst] = req[src]
        return (f"{p.base_url}/v1/messages",
                {"x-api-key": p.api_key, "anthropic-version": "2023-06-01"}, body)

    def read(self, d):
        kind = d.get("type")
        if kind == "message":
            u = d["usage"]
            return Chunk("".join(b.get("text", "") for b in d["content"]),
                         self.FINISH.get(d["stop_reason"], "stop"),
                         u["input_tokens"], u["output_tokens"])
        if kind == "message_start":
            return Chunk(tokens_in=d["message"]["usage"]["input_tokens"])
        if kind == "content_block_delta":
            return Chunk(d["delta"].get("text", ""))
        if kind == "message_delta":
            stop = d["delta"].get("stop_reason")
            return Chunk(finish=self.FINISH.get(stop, "stop") if stop else None,
                         tokens_out=(d.get("usage") or {}).get("output_tokens"))
        return Chunk()


ADAPTERS = {"openai": OpenAIStyle(), "gemini": Gemini(), "anthropic": Anthropic()}


def _retry_after(resp, body: str) -> float:
    try:
        return float(resp.headers["retry-after"])
    except (KeyError, ValueError):
        m = re.search(r'"retryDelay":\s*"([\d.]+)s"', body)  # Gemini puts it in the body
        return float(m.group(1)) if m else 0.0


def sort_error(resp, body: str) -> ProviderError:
    code, short = resp.status_code, body[:300]
    if code == 429:
        return ProviderError("rate_limited", short, retry_after=_retry_after(resp, body))
    # Gemini answers 400, not 401, for a bad key. That is our fault, not the caller's.
    if code in (401, 403) or "API_KEY_INVALID" in body:
        return ProviderError("auth", "provider rejected the gateway's credentials")
    if code in (404, 408) or code >= 500:
        return ProviderError(f"http_{code}", short)
    return ProviderError("bad_request", short, failover=False)


def _network(e) -> ProviderError:
    return ProviderError("timeout" if isinstance(e, httpx.TimeoutException) else "network",
                         type(e).__name__)


async def complete(client, target, req) -> Chunk:
    ad = ADAPTERS[target.provider.type]
    url, headers, body = ad.build(target.provider, target.model, req, False)
    try:
        resp = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as e:
        raise _network(e) from e
    if resp.status_code != 200:
        raise sort_error(resp, resp.text)
    try:
        out = ad.read(resp.json())
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ProviderError("bad_reply", "provider sent an unreadable reply") from e
    if not out.finish:
        raise ProviderError("bad_reply", "provider sent no finish reason")
    return out


async def stream(client, target, req):
    ad = ADAPTERS[target.provider.type]
    url, headers, body = ad.build(target.provider, target.model, req, True)
    finished = False
    try:
        async with client.stream("POST", url, headers=headers, json=body) as resp:
            if resp.status_code != 200:
                raise sort_error(resp, (await resp.aread()).decode(errors="replace"))
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                event = json.loads(data)
                if "error" in event:
                    raise ProviderError("stream_error", str(event["error"])[:300])
                chunk = ad.read(event)
                finished = finished or bool(chunk.finish)
                yield chunk
    except httpx.HTTPError as e:
        raise _network(e) from e
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ProviderError("bad_reply", "provider sent an unreadable stream") from e
    if not finished:  # a clean socket close is not proof that the answer is complete
        raise ProviderError("cut_off", "stream ended before the answer was complete")
