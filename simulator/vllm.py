"""Stands in for a vLLM server, for tests without a GPU. It has the parts that matter to a gateway: a
batch with a limited number of places, a queue, a cache for repeated beginnings of prompts, and
/metrics with the names of the real server. The speeds are invented, so they say nothing about vLLM."""
import asyncio
import json
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

BLOCK = 16  # tokens; a real server also caches whole blocks only
app = FastAPI()
s = {}


def reset(places=8, prefix_cache=True, step_ms=8.0, step_ms_per_request=.3, prefill_ms_per_token=.15):
    s.clear()
    s.update(places=places, prefix_cache=prefix_cache, step_ms=step_ms, step_ms_per_request=step_ms_per_request, prefill_ms_per_token=prefill_ms_per_token,
             running=[], waiting=[], cache=set(), engine=None, queries=0, hits=0, queue_sum=0.0, queue_count=0, prompt=0, generated=0)


reset()


class Job:
    def __init__(self, words, length):
        self.words, self.left, self.out, self.came = words, length, asyncio.Queue(), time.monotonic()


def cached_tokens(words):
    """The longest beginning that was seen before, in whole blocks."""
    blocks, known = [hash(tuple(words[:i])) for i in range(BLOCK, len(words) + 1, BLOCK)], 0
    if s["prefix_cache"]:
        while known < len(blocks) and blocks[known] in s["cache"]:
            known += 1
        s["cache"].update(blocks)
    return known * BLOCK


async def engine():
    """One step makes one token for every running request. That is why batches pay off."""
    while s["running"] or s["waiting"]:
        work = s["step_ms"]
        while s["waiting"] and len(s["running"]) < s["places"]:
            job = s["waiting"].pop(0)
            hit = cached_tokens(job.words)
            s["queries"] += len(job.words)
            s["hits"] += hit
            s["queue_sum"] += time.monotonic() - job.came
            s["queue_count"] += 1
            work += (len(job.words) - hit) * s["prefill_ms_per_token"]
            s["running"].append(job)
        work += len(s["running"]) * s["step_ms_per_request"]
        await asyncio.sleep(work / 1000)
        for job in list(s["running"]):
            job.left -= 1
            s["generated"] += 1
            job.out.put_nowait(job.left)
            if not job.left:
                s["running"].remove(job)
    s["engine"] = None


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    words = " ".join(m["content"] or "" for m in body["messages"]).split()
    job = Job(words, min(body.get("max_tokens") or 32, 400))
    s["prompt"] += len(words)
    s["waiting"].append(job)
    if not s["engine"]:
        s["engine"] = asyncio.ensure_future(engine())
    usage = {"prompt_tokens": len(words), "completion_tokens": job.left, "total_tokens": len(words) + job.left}

    async def tokens():
        try:
            while True:
                left = await job.out.get()
                yield left
                if not left:
                    return
        finally:  # the caller left: the place is free for others
            for line in (s["waiting"], s["running"]):
                if job in line:
                    line.remove(job)
    if not body.get("stream"):
        text = "".join(["word " async for _ in tokens()])
        return {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": usage}

    async def events():
        async for _ in tokens():
            yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {"content": "word "}, "finish_reason": None}]}) + "\n\n"
        yield 'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        yield "data: " + json.dumps({"choices": [], "usage": usage}) + "\n\ndata: [DONE]\n\n"
    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/metrics")
async def metrics():
    if s.get("metrics_down"):
        return PlainTextResponse("down", 503)
    label = 'engine="0",model_name="stand-in"'
    rows = {"vllm:num_requests_running": len(s["running"]), "vllm:num_requests_waiting": s.get("pretend_waiting", len(s["waiting"])),
            "vllm:kv_cache_usage_perc": len(s["running"]) / s["places"],
            "vllm:prefix_cache_queries_total": s["queries"], "vllm:prefix_cache_hits_total": s["hits"],
            "vllm:prompt_tokens_total": s["prompt"], "vllm:generation_tokens_total": s["generated"],
            "vllm:request_queue_time_seconds_sum": s["queue_sum"], "vllm:request_queue_time_seconds_count": s["queue_count"]}
    bucket = f'vllm:request_queue_time_seconds_bucket{{{label},le="+Inf"}} {s["queue_count"]}\n'
    return PlainTextResponse("# TYPE vllm:num_requests_waiting gauge\n" + bucket + "".join(f"{k}{{{label}}} {v}\n" for k, v in rows.items()))


@app.get("/health")
async def health():
    return {}


@app.post("/control")
async def control(req: Request):
    body = await req.json()
    if body.pop("reset", False):
        reset(**body)
    else:
        s.update(body)
    return JSONResponse({"ok": True})
