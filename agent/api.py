"""Runs the agent for the website and streams its steps as server-sent events."""
import asyncio
import hashlib
import json
import os
import uuid
from collections import OrderedDict

import httpx
from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from openai import APIError, APIStatusError
from pydantic import BaseModel, Field

from .graph import build_graph

router = APIRouter()

# Conversations live in memory and are gone after a restart. For real use, swap in a database
# checkpointer; the graph does not change.
memory = InMemorySaver()
conversations: OrderedDict[str, None] = OrderedDict()
MAX_CONVERSATIONS = 200


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation: str | None = Field(None, max_length=40)
    route: str = Field("demo", max_length=40)
    break_provider: bool = False


class Decision(BaseModel):
    conversation: str = Field(max_length=40)
    approved: bool
    note: str = Field("", max_length=300)
    route: str = Field("demo", max_length=40)


def thread_name(authorization, conversation):
    # The key is part of the name, so nobody can open a conversation with another team's id.
    return hashlib.sha256(f"{authorization}|{conversation}".encode()).hexdigest()


async def with_pulse(source, every=1.0):
    """Passes everything on, and None when nothing came for a while. Networks on the way may hold back
    a small message until the next one follows, so there has to be a next one."""
    queue, end = asyncio.Queue(), object()

    async def fill():
        try:
            async for part in source:
                queue.put_nowait(part)
            queue.put_nowait(end)
        except Exception as e:
            queue.put_nowait(e)
    job = asyncio.create_task(fill())
    try:
        while True:
            try:
                part = await asyncio.wait_for(queue.get(), every)
            except TimeoutError:
                yield None
                continue
            if part is end:
                return
            if isinstance(part, Exception):
                raise part
            yield part
    finally:
        job.cancel()


async def set_provider(mode):
    async with httpx.AsyncClient(timeout=5) as client:
        await client.post(f"{os.environ['SIMULATOR_URL']}/alpha/control", json={"mode": mode})


def respond(request, authorization, conversation, route, graph_input, break_provider=False):
    llm = ChatOpenAI(
        base_url=f"http://127.0.0.1:{request.scope['server'][1]}/v1",
        api_key=authorization.removeprefix("Bearer ").strip() or "missing",  # the caller's own budget
        model=route,
        max_retries=0,  # the gateway already deals with failures
        include_response_headers=True,
        default_headers={"cache-control": "no-cache"},
    )
    graph = build_graph(llm, memory)
    config = {"configurable": {"thread_id": thread_name(authorization, conversation)}}
    can_break = break_provider and bool(os.getenv("SIMULATOR_URL"))

    async def events():
        def sse(data):
            return f"data: {json.dumps(data)}\n\n"

        broken = False
        yield sse({"status": "conversation", "id": conversation})
        try:
            async for part in with_pulse(graph.astream(graph_input, config, stream_mode="custom", version="v2")):
                if part is None:
                    yield ": still working\n\n"  # a comment, which readers of the stream ignore
                    continue
                event = part["data"]
                yield sse(event)
                if can_break and not broken and event["status"] == "finished":
                    await set_provider("hang")
                    broken = True
                    yield sse({"status": "provider_broken"})
            state = await graph.aget_state(config)
            if state.interrupts:
                yield sse({"status": "waiting", **state.interrupts[0].value})
            else:
                yield sse({"status": "done"})
        except APIStatusError as e:
            detail = e.body if isinstance(e.body, dict) else {}
            yield sse({"status": "failed", "text": detail.get("message", "The gateway refused the request.")})
        except APIError:
            yield sse({"status": "failed", "text": "The gateway did not respond."})
        finally:
            if broken:
                await set_provider("ok")

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"cache-control": "no-cache, no-transform", "x-accel-buffering": "no"})


@router.post("/demo/agent")
async def send_message(body: Message, request: Request, authorization: str = Header("")):
    conversation = body.conversation or uuid.uuid4().hex
    thread = thread_name(authorization, conversation)
    conversations[thread] = None
    conversations.move_to_end(thread)
    while len(conversations) > MAX_CONVERSATIONS:
        await memory.adelete_thread(conversations.popitem(last=False)[0])
    return respond(request, authorization, conversation, body.route, {"message": body.message}, body.break_provider)


@router.post("/demo/agent/decision")
async def decide(body: Decision, request: Request, authorization: str = Header("")):
    config = {"configurable": {"thread_id": thread_name(authorization, body.conversation)}}
    state = await build_graph(None, memory).aget_state(config)
    if not state.interrupts:
        return JSONResponse({"error": {"message": "Nothing is waiting for approval in this conversation."}}, 409)
    return respond(request, authorization, body.conversation, body.route,
                   Command(resume={"approved": body.approved, "note": body.note}))
