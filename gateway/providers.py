"""Provider adapters. Each one only translates: build a request, read a reply, read a stream event.
The HTTP work and error sorting are shared."""
import json
import re
import uuid
from dataclasses import dataclass, field

import orjson

from .http import NetworkProblem


class ProviderError(Exception):
    """failover=False means the request itself is wrong, so another provider will not help.
    healthy=True means the provider works, although this answer was no use. usage is what it cost.
    sent=False means that the provider never saw the request."""

    def __init__(self, kind, message, failover=True, retry_after=0.0, healthy=False, usage=None, sent=True):
        super().__init__(message)
        self.kind, self.message, self.sent = kind, message, sent
        self.failover, self.retry_after = failover, retry_after
        self.healthy, self.usage = healthy or not failover, usage


    @property
    def billing(self) -> str:
        """Did this call cost money? Only a clear refusal is free. After a timeout or a 500 nobody can say."""
        if self.usage:
            return "billed"
        refused = self.kind in ("rate_limited", "auth", "bad_request", "refused_request", "http_404")
        return "none" if refused or not self.sent else "possible"

    @property
    def repeatable(self) -> bool:
        """May the same provider be asked again? Not after a timeout: it can still be writing the first answer."""
        return self.kind in ("rate_limited", "network", "http_408") or self.kind.startswith("http_5")


@dataclass
class Chunk:
    text: str = ""
    finish: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    # Pieces of tool calls: (position, id, name, more arguments, signature). In a stream one call
    # arrives in many pieces. `tool_calls` holds finished calls only.
    pieces: list = field(default_factory=list)
    tool_calls: list = field(default_factory=list)


class CallBuilder:
    """Puts the pieces of tool calls together."""

    def __init__(self):
        self.calls = {}

    def add(self, chunk):
        for position, id_, name, arguments, signature in chunk.pieces:
            if position is None:  # some providers send whole calls and do not number them
                position = f"n{len(self.calls)}"
            call = self.calls.setdefault(position, {"id": "", "name": "", "arguments": "", "signature": None})
            call["id"] = call["id"] or id_ or ""
            call["name"] += name or ""
            call["arguments"] += arguments or ""
            call["signature"] = signature or call["signature"]
        if chunk.finish and self.calls:
            chunk.tool_calls = [{**c, "id": c["id"] or f"call_{uuid.uuid4().hex[:24]}"} for c in self.calls.values()]
            if chunk.finish == "stop":
                chunk.finish = "tool_calls"
        return chunk


def tool_names(messages):
    return {c["id"]: c["function"]["name"] for m in messages for c in m.get("tool_calls") or ()}


def turns(messages):
    """OpenAI sends each tool result as a message. The others want all results of one step together,
    in the order of the calls."""
    order, group = {}, []
    for m in messages:
        if m["role"] == "tool":
            group.append(m)
            continue
        if group:
            yield "tool", sorted(group, key=lambda g: order[g["tool_call_id"]])
            group = []
        order = {c["id"]: i for i, c in enumerate(m.get("tool_calls") or ())}
        if m["role"] != "system":
            yield m["role"], m
    if group:
        yield "tool", sorted(group, key=lambda g: order[g["tool_call_id"]])


def system_text(req, extra=""):
    return "\n\n".join([m["content"] for m in req["messages"] if m["role"] == "system"] + ([extra] if extra else []))


class OpenAIStyle:
    """OpenAI, Ollama and anything else that speaks /chat/completions."""

    def build(self, p, model, req, stream):
        messages = [{**m, "content": m["content"] or None} if m.get("tool_calls") else m for m in req["messages"]]
        body = {"model": model, "messages": messages, "stream": stream,
                p.max_tokens_field: req["max_tokens"]}
        for k in ("temperature", "top_p", "stop", "tools", "tool_choice", "parallel_tool_calls", "response_format"):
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
                     usage.get("prompt_tokens"), usage.get("completion_tokens"),
                     [(c.get("index"), c.get("id"), (c.get("function") or {}).get("name"),
                       (c.get("function") or {}).get("arguments"), None) for c in part.get("tool_calls") or ()])


class Gemini:
    FINISH = {"STOP": "stop", "MAX_TOKENS": "length"}

    def build(self, p, model, req, stream):
        system, names = system_text(req), tool_names(req["messages"])
        contents = []
        for role, m in turns(req["messages"]):
            if role == "tool":
                contents.append({"role": "user", "parts": [
                    {"functionResponse": {"name": names[r["tool_call_id"]], "response": self._result(r["content"])}} for r in m]})
                continue
            parts = [{"text": m["content"]}] if m["content"] or not m.get("tool_calls") else []
            for i, c in enumerate(m.get("tool_calls") or ()):
                part = {"functionCall": {"name": c["function"]["name"], "args": json.loads(c["function"]["arguments"])}}
                # Gemini 3 refuses the first call of a step without its signature. Calls that another
                # model made have none, and this value is Google's documented way to say so.
                signature = req.get("signatures", {}).get(c["id"]) or ("skip_thought_signature_validator" if i == 0 else None)
                if signature:
                    part["thoughtSignature"] = signature
                parts.append(part)
            contents.append({"role": "model" if role == "assistant" else "user", "parts": parts})
        gen = {"maxOutputTokens": req["max_tokens"]}
        if req.get("temperature") is not None:
            gen["temperature"] = req["temperature"]
        if req.get("top_p") is not None:
            gen["topP"] = req["top_p"]
        if req.get("stop"):
            gen["stopSequences"] = req["stop"]
        body = {"contents": contents, "generationConfig": gen}
        if form := req.get("response_format"):
            gen["responseMimeType"] = "application/json"
            if form["type"] == "json_schema":
                gen["responseJsonSchema"] = form["json_schema"]["schema"]
        if tools := req.get("tools"):
            body["tools"] = [{"functionDeclarations": [
                {"name": t["function"]["name"], "description": t["function"]["description"],
                 **({"parametersJsonSchema": t["function"]["parameters"]} if t["function"].get("parameters") else {})}
                for t in tools]}]
            if choice := req.get("tool_choice"):
                body["toolConfig"] = {"functionCallingConfig": {"mode": "ANY", **(
                    {"allowedFunctionNames": [choice["function"]["name"]]} if isinstance(choice, dict) else {})}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        verb = "streamGenerateContent?alt=sse" if stream else "generateContent"
        return (f"{p.base_url}/v1beta/models/{model}:{verb}", {"x-goog-api-key": p.api_key}, body)

    @staticmethod
    def _result(text):
        """Gemini wants an object, and tools often return a list or plain text."""
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        return value if isinstance(value, dict) else {"result": value}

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
        pieces = [(None, x["functionCall"].get("id"), x["functionCall"]["name"],
                   json.dumps(x["functionCall"].get("args") or {}, ensure_ascii=False), x.get("thoughtSignature"))
                  for x in parts if "functionCall" in x]
        return Chunk(text, finish, u.get("promptTokenCount"), out, pieces)


class Anthropic:
    FINISH = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length",
              "refusal": "content_filter", "tool_use": "tool_calls"}

    def build(self, p, model, req, stream):
        body = {"model": model, "max_tokens": req["max_tokens"], "stream": stream, "messages": [
            {"role": "assistant" if role == "assistant" else "user", "content": self._blocks(role, m)}
            for role, m in turns(req["messages"])]}
        asks = []
        if tools := req.get("tools"):
            body["tools"] = [{"name": t["function"]["name"], "description": t["function"]["description"],
                              "input_schema": t["function"].get("parameters") or {"type": "object"}} for t in tools]
            if req.get("parallel_tool_calls") is False:
                body["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
            # Newer Claude models refuse a forced call, so ask in words. The gateway checks the answer.
            if choice := req.get("tool_choice"):
                name = choice["function"]["name"] if isinstance(choice, dict) else "one of the tools"
                asks.append(f"You must call {name} now. Do not answer in text.")
        if form := req.get("response_format"):
            if form["type"] == "json_schema":
                body["output_config"] = {"format": {"type": "json_schema", "schema": self._closed(form["json_schema"]["schema"])}}
            else:
                asks.append("Answer with one JSON object and nothing else.")
        system = system_text(req, " ".join(asks))
        if system:
            body["system"] = system
        for src, dst in (("temperature", "temperature"), ("top_p", "top_p"),
                         ("stop", "stop_sequences")):
            if req.get(src) is not None:
                body[dst] = req[src]
        return (f"{p.base_url}/v1/messages",
                {"x-api-key": p.api_key, "anthropic-version": "2023-06-01"}, body)

    @staticmethod
    def _blocks(role, m):
        clean = lambda id_: re.sub(r"[^a-zA-Z0-9_-]", "_", id_)  # the only signs allowed in an id
        if role == "tool":
            return [{"type": "tool_result", "tool_use_id": clean(r["tool_call_id"]), "content": r["content"]} for r in m]
        if not m.get("tool_calls"):
            return m["content"]
        text = [{"type": "text", "text": m["content"]}] if m["content"].strip() else []
        return text + [{"type": "tool_use", "id": clean(c["id"]), "name": c["function"]["name"],
                        "input": json.loads(c["function"]["arguments"])} for c in m["tool_calls"]]

    @classmethod
    def _closed(cls, schema):
        """Anthropic wants every object to say that it has no other fields."""
        if isinstance(schema, list):
            return [cls._closed(x) for x in schema]
        if not isinstance(schema, dict):
            return schema
        out = {k: cls._closed(v) for k, v in schema.items()}
        if out.get("type") == "object" and "properties" in out:
            out.setdefault("additionalProperties", False)
        return out

    def read(self, d):
        kind = d.get("type")
        if kind == "message":
            u = d["usage"]
            return Chunk("".join(b.get("text", "") for b in d["content"]),
                         self.FINISH.get(d["stop_reason"], "stop"),
                         u["input_tokens"], u["output_tokens"],
                         [(None, b["id"], b["name"], json.dumps(b["input"], ensure_ascii=False), None)
                          for b in d["content"] if b["type"] == "tool_use"])
        if kind == "message_start":
            return Chunk(tokens_in=d["message"]["usage"]["input_tokens"])
        if kind == "content_block_start" and d["content_block"]["type"] == "tool_use":
            return Chunk(pieces=[(d["index"], d["content_block"]["id"], d["content_block"]["name"], "", None)])
        if kind == "content_block_delta":
            if "partial_json" in d["delta"]:
                return Chunk(pieces=[(d["index"], None, None, d["delta"]["partial_json"], None)])
            return Chunk(d["delta"].get("text", ""))
        if kind == "message_delta":
            stop = d["delta"].get("stop_reason")
            return Chunk(finish=self.FINISH.get(stop, "stop") if stop else None,
                         tokens_out=(d.get("usage") or {}).get("output_tokens"))
        return Chunk()


ADAPTERS = {"openai": OpenAIStyle(), "vllm": OpenAIStyle(), "gemini": Gemini(), "anthropic": Anthropic()}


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


def _for_shape(error, req):
    """Providers accept different parts of JSON schema, so one may refuse what another can do."""
    if error.kind == "bad_request" and ("tools" in req or "response_format" in req):
        return ProviderError("refused_request", error.message, healthy=True)
    return error


async def complete(http, target, req) -> Chunk:
    ad = ADAPTERS[target.provider.type]
    url, headers, body = ad.build(target.provider, target.model, req, False)
    try:
        async with http.send(url, headers, body) as resp:
            raw = await resp.read()
    except NetworkProblem as e:
        raise ProviderError(e.kind, str(e), sent=e.sent) from e
    if resp.status_code != 200:
        raise _for_shape(sort_error(resp, raw.decode(errors="replace")), req)
    try:
        out = CallBuilder().add(ad.read(orjson.loads(raw)))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ProviderError("bad_reply", "provider sent an unreadable reply") from e
    if not out.finish:
        raise ProviderError("bad_reply", "provider sent no finish reason")
    return out


async def stream(http, target, req):
    ad = ADAPTERS[target.provider.type]
    url, headers, body = ad.build(target.provider, target.model, req, True)
    finished, calls = False, CallBuilder()
    try:
        async with http.send(url, headers, body) as resp:
            if resp.status_code != 200:
                raise _for_shape(sort_error(resp, (await resp.read()).decode(errors="replace")), req)
            async for line in resp.lines():
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if not data or data == b"[DONE]":
                    continue
                event = orjson.loads(data)
                if "error" in event:
                    raise ProviderError("stream_error", str(event["error"])[:300])
                chunk = calls.add(ad.read(event))
                finished = finished or bool(chunk.finish)
                yield chunk
    except NetworkProblem as e:
        raise ProviderError(e.kind, str(e), sent=e.sent) from e
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ProviderError("bad_reply", "provider sent an unreadable stream") from e
    if not finished:  # a clean socket close is not proof that the answer is complete
        raise ProviderError("cut_off", "stream ended before the answer was complete")
