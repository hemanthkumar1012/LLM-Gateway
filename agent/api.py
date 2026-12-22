"""Streams a run of the agent to the browser as server-sent events."""
import json
import os

import httpx
from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from langchain_openai import ChatOpenAI
from openai import APIError, APIStatusError
from pydantic import BaseModel, Field

from .graph import build_graph

router = APIRouter()


class AgentRequest(BaseModel):
    complaint: str = Field(min_length=1, max_length=1000)
    route: str = Field("demo", max_length=40)
    break_provider: bool = False


async def set_provider(mode):
    async with httpx.AsyncClient(timeout=5) as client:
        await client.post(f"{os.environ['SIMULATOR_URL']}/alpha/control", json={"mode": mode})


@router.post("/demo/agent")
async def run_agent(body: AgentRequest, request: Request, authorization: str = Header("")):
    llm = ChatOpenAI(
        base_url=f"http://127.0.0.1:{request.scope['server'][1]}/v1",
        api_key=authorization.removeprefix("Bearer ").strip() or "missing",  # the caller's own budget
        model=body.route,
        max_retries=0,  # the gateway already deals with failures
        include_response_headers=True,
        default_headers={"cache-control": "no-cache"},
    )
    can_break = body.break_provider and bool(os.getenv("SIMULATOR_URL"))

    async def events():
        def sse(data):
            return f"data: {json.dumps(data)}\n\n"

        broken = False
        try:
            async for part in build_graph(llm).astream(
                    {"complaint": body.complaint}, stream_mode="custom", version="v2"):
                event = part["data"]
                yield sse(event)
                if can_break and not broken and event["status"] == "finished":
                    await set_provider("hang")
                    broken = True
                    yield sse({"status": "provider_broken"})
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
                             headers={"cache-control": "no-cache", "x-accel-buffering": "no"})
