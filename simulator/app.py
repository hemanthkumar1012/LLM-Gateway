"""Fake OpenAI-style providers whose failures can be switched on and off."""
import asyncio
import contextlib
import json
import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .script import scripted_reply

app = FastAPI()
state: dict[str, dict] = {}
MAX_PROVIDERS = 5000
MODES = ("ok", "slow", "error", "hang", "ratelimit", "cut", "badrequest")


def get(name):
    while len(state) > MAX_PROVIDERS:
        state.pop(next(iter(state)))  # the oldest; it starts again as working
    return state.setdefault(name, {"mode": "ok", "latency_ms": 80, "calls": 0, "slow_every": 0, "last_prompt": "",
                                   "capacity": 0, "gate": None})


RESET_S = float(os.getenv("SIM_RESET_S", "0"))  # public demo: one visitor's breakage must not stay


def public(s):
    if RESET_S and not s.get("private") and s["mode"] != "ok" and time.monotonic() - s.get("since", 0) > RESET_S:
        s["mode"] = "ok"

    return {k: v for k, v in s.items() if k not in ("gate", "since")}


@app.get("/control")
async def show():
    return {n: public(s) for n, s in state.items()}


@app.post("/{name}/control")
async def control(name: str, req: Request):
    body = await req.json()
    if body.get("mode", "ok") not in MODES:
        return JSONResponse({"error": f"mode must be one of {MODES}"}, 400)
    get(name).update({k: body[k] for k in ("mode", "latency_ms", "calls", "slow_every", "capacity", "private") if k in body})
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
    if mode == "ratelimit":
        return JSONResponse({"error": "slow down"}, 429, headers={"retry-after": "2"})
    if mode == "badrequest":
        return JSONResponse({"error": "invalid request"}, 400)
    s["last_prompt"] = body["messages"][-1]["content"]
    s["last_max_tokens"] = body.get("max_tokens")
    if mode == "slow" or (s["slow_every"] and s["calls"] % s["slow_every"] == 0):
        await asyncio.sleep(1.5)
    if mode == "hang":
        await asyncio.sleep(120)
    async with s["gate"] or contextlib.nullcontext():
        await asyncio.sleep(s["latency_ms"] / 1000)
    prompt = body["messages"][-1]["content"]
    answer = scripted_reply(body["messages"]) or f"This is a simulated answer from {name.split("-")[-1]}. You asked: {prompt[:300]}"
    words = answer.split(" ")
    usage = {"prompt_tokens": sum(len(m["content"]) for m in body["messages"]) // 4 + 1,
             "completion_tokens": len(words)}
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
