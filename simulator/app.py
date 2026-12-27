"""Fake OpenAI-style providers whose failures can be switched on and off."""
import asyncio
import contextlib
import json
import os
import random
import time
import zlib

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .script import scripted_reply, structured_reply

app = FastAPI()
state: dict[str, dict] = {}
MAX_PROVIDERS = 5000
PLAIN = (80, 0, 0)
# In the demo, the three providers of a workspace differ the way real ones do: good and slow, cheap,
# and small, fast and not very reliable. (Typical ms, spread, share of failures.) Tests need calm ones.
CHARACTERS = {"alpha": (260, .35, .004), "beta": (170, .45, .02), "gamma": (90, .7, .05)} if os.getenv("SIM_CHARACTERS") == "true" else {}
STANDS_FOR = {"alpha": "the stand-in for Gemini 3.8 Flash", "beta": "the stand-in for Gemini 3.5 Flash-Lite", "gamma": "the stand-in for Llama 3.2"}
MODES = ("ok", "slow", "error", "hang", "ratelimit", "cut", "badrequest", "badjson")


def speaker(name):
    slot = name.split("-")[-1]
    return STANDS_FOR.get(slot, slot) if CHARACTERS else slot


def get(name):
    while len(state) > MAX_PROVIDERS:
        state.pop(next(iter(state)))  # the oldest; it starts again as working
    latency_ms, spread, fail_share = CHARACTERS.get(name.rpartition("-")[2], PLAIN) if "-" in name else PLAIN
    return state.setdefault(name, {"mode": "ok", "latency_ms": latency_ms, "calls": 0, "slow_every": 0, "fail_share": fail_share, "spread": spread, "billed": [0, 0], "last_prompt": "",
                                   "capacity": 0, "gate": None})


RESET_S = float(os.getenv("SIM_RESET_S", "0"))  # public demo: one visitor's breakage must not stay


def public(s):
    if RESET_S and not s.get("private") and s["mode"] != "ok" and time.monotonic() - s.get("since", 0) > RESET_S:
        s["mode"] = "ok"

    return {k: v for k, v in s.items() if k not in ("gate", "since", "last_body")}


@app.get("/control")
async def show():
    return {n: public(s) for n, s in state.items()}


@app.get("/{name}/last")
async def last(name: str):
    return get(name).get("last_body")


hooks = []


@app.post("/hooks/{rest:path}")
async def hook(rest: str, req: Request):
    """Stands in for Slack in the tests."""
    hooks.append(await req.json())


@app.get("/hooks")
async def show_hooks():
    return hooks[-50:]


@app.post("/{name}/control")
async def control(name: str, req: Request):
    body = await req.json()
    if body.get("mode", "ok") not in MODES:
        return JSONResponse({"error": f"mode must be one of {MODES}"}, 400)
    get(name).update({k: body[k] for k in ("mode", "latency_ms", "calls", "slow_every", "fail_share", "spread", "capacity", "private") if k in body})
    get(name)["since"] = time.monotonic()
    if "capacity" in body:  # only this many calls are worked on at once, the rest queue inside
        get(name)["gate"] = asyncio.Semaphore(body["capacity"]) if body["capacity"] else None
    return public(get(name))


@app.post("/{name}/chat/completions")
async def chat(name: str, req: Request):
    s, body = get(name), await req.json()
    s["calls"] += 1
    public(s)
    mode = s["mode"]
    if mode == "error":
        return JSONResponse({"error": "simulated outage"}, 503)
    if s["fail_share"] and random.random() < s["fail_share"]:
        return JSONResponse({"error": "simulated hiccup"}, 503)
    if mode == "ratelimit":
        return JSONResponse({"error": "slow down"}, 429, headers={"retry-after": "2"})
    if mode == "badrequest":
        return JSONResponse({"error": "invalid request"}, 400)
    s["last_prompt"] = body["messages"][-1]["content"]
    s["last_body"] = body
    s["last_max_tokens"] = body.get("max_tokens")
    if mode == "slow" or (s["slow_every"] and s["calls"] % s["slow_every"] == 0):
        await asyncio.sleep(1.5)
    if mode == "hang":
        await asyncio.sleep(120)
    async with s["gate"] or contextlib.nullcontext():
        # Real answer times have a long tail; spread 0.6 means that 1 in 20 takes almost 3 times as long.
        await asyncio.sleep(s["latency_ms"] / 1000 * random.lognormvariate(0, s["spread"]))
    prompt = body["messages"][-1]["content"]
    text, calls = structured_reply(body, broken=mode == "badjson")
    if calls:
        usage = {"prompt_tokens": len(json.dumps(body["messages"])) // 4 + 1, "completion_tokens": 20}
        if not body.get("stream"):
            return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": calls},
                                 "finish_reason": "tool_calls"}], "usage": usage}
        return StreamingResponse(call_events(calls, usage), media_type="text/event-stream")
    answer = text or scripted_reply(body["messages"]) or f"This is a simulated answer from {speaker(name)}. You asked: {prompt[:300]}"
    # "gamma" is the small local model of the workspaces: now and then it gives up.
    if name.endswith("-gamma") and not text and zlib.crc32(prompt.encode()) % 4 == 0:
        answer = "Sorry, I cannot help with that."
    words = answer.split(" ")
    usage = {"prompt_tokens": sum(len(m["content"] or "") for m in body["messages"]) // 4 + 1,
             "completion_tokens": len(words)}
    s["billed"] = [s["billed"][0] + usage["prompt_tokens"], s["billed"][1] + usage["completion_tokens"]]
    if not body.get("stream"):
        return {"choices": [{"message": {"role": "assistant", "content": " ".join(words)},
                             "finish_reason": "stop"}], "usage": usage}

    async def events():
        text = " ".join(words)
        for i, w in enumerate(text[j:j + 7] for j in range(0, len(text), 7)):
            if mode == "cut" and i == 4:
                return
            yield "data: " + json.dumps({"choices": [{"delta": {"content": w}}]}) + "\n\n"
            await asyncio.sleep(0.02)
        yield 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
        yield "data: " + json.dumps({"choices": [], "usage": usage}) + "\n\n"
        yield "data: [DONE]\n\n"
    return StreamingResponse(events(), media_type="text/event-stream")


async def call_events(calls, usage):
    """Real providers send the arguments of a tool call in small pieces."""
    def event(delta, finish=None):
        return "data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]}) + "\n\n"
    for i, c in enumerate(calls):
        text = c["function"]["arguments"]
        yield event({"tool_calls": [{"index": i, "id": c["id"], "type": "function",
                                     "function": {"name": c["function"]["name"], "arguments": ""}}]})
        for j in range(0, len(text), 9):
            yield event({"tool_calls": [{"index": i, "function": {"arguments": text[j:j + 9]}}]})
            await asyncio.sleep(0.01)
    yield event({}, "tool_calls")
    yield "data: " + json.dumps({"choices": [], "usage": usage}) + "\n\n"
    yield "data: [DONE]\n\n"
