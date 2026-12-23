"""Asks every model every task once, inside a budget. What a policy would have chosen is worked out later."""
import asyncio
import random

from gateway.providers import ProviderError

from .runs import UNBILLED


def request_for(task, thinking=0):
    """`thinking` is room for models that think first. Those tokens count towards the limit of the answer."""
    return {"task": task.id, "messages": [{"role": "user", "content": task.input}], "max_tokens": task.max_tokens + thinking}


def worst_case(task, target, thinking=0) -> int:
    """No tokenizer makes more tokens than there are bytes. The 64 are for the wrapping of a message."""
    return target.cost(len(task.input.encode()) + 64, task.max_tokens + thinking)


async def collect(log, tasks, models, backend, *, max_usd, max_requests, concurrency=4, retries=0, wait_s=1.0, thinking=0):
    limit = int(max_usd * 1_000_000)
    order = list(tasks)
    random.Random(log.header["seed"]).shuffle(order)  # if the money ends early, what we have is still a fair sample
    todo = iter([(t, m) for t in order for m in models
                 if log.cells.get((t.id, m.id), {}).get("outcome") in (None, *UNBILLED)])
    state = {"stopped": None, "sent": 0}

    def hold(task, target) -> bool:
        """Nothing here waits, so two workers can never hold the same money."""
        amount = worst_case(task, target, thinking)
        if state["stopped"]:
            return False
        if log.requests >= max_requests:
            state["stopped"] = "requests"
        elif log.committed_micro + amount > limit:
            state["stopped"] = "budget"
        else:
            log.add({"event": "sent", "task": task.id, "target": target.id, "held_micro": amount})
            state["sent"] += 1
            return True
        return False

    async def once(task, target):
        """Returns how long to wait before another try, or None if there must not be one."""
        done = {"event": "done", "task": task.id, "target": target.id, "outcome": "cancelled", "cost_micro": None,
                "tokens_in": None, "tokens_out": None, "ms": None, "finish": None, "text": ""}
        again = None
        try:
            chunk, ms = await backend.call(target, request_for(task, thinking))
            done.update(outcome="ok", text=chunk.text, finish=chunk.finish, ms=ms,
                        tokens_in=chunk.tokens_in, tokens_out=chunk.tokens_out)
            if chunk.tokens_in is not None and chunk.tokens_out is not None:
                done["cost_micro"] = target.cost(chunk.tokens_in, chunk.tokens_out)
                if done["cost_micro"] > log.cells[task.id, target.id]["held_micro"]:
                    state["stopped"] = "cost above the hold"  # the price or the count is not what we think
        except ProviderError as e:
            done["outcome"] = e.kind  # never the message: it can repeat the prompt
            if e.kind in UNBILLED:
                done["cost_micro"] = 0
            if e.kind == "auth":
                state["stopped"] = "the provider refused the key"
            if e.kind == "rate_limited":
                again = min(max(e.retry_after, wait_s), 60)
        finally:
            log.add(done)
        return again

    async def worker():
        for task, target in todo:
            for attempt in range(retries + 1):
                if not hold(task, target):
                    return
                wait = await once(task, target)
                if wait is None or attempt == retries:
                    break
                await asyncio.sleep(wait * random.uniform(1, 1.5))

    async with asyncio.TaskGroup() as group:
        for _ in range(concurrency):
            group.create_task(worker())
    return {**state, "requests": log.requests, "committed_usd": log.committed_micro / 1e6}
