"""Four ways to choose a model. Each one returns the order in which models would be asked, and may
only look at what is known before the call: the text of the request, never its category or answer."""
import asyncio
import contextlib
import random
import socket
import subprocess

from redis.asyncio import Redis
from redis.exceptions import RedisError

from gateway.config import Settings, Space, Team
from gateway.learner import Learner, kind_of
from gateway.store import Store


def _kind(task):
    return kind_of([{"role": "user", "content": task.input}])


def _first(target, models):
    return [target] + [m for m in models if m is not target]


def strongest(task, models):
    return list(models)


def cheapest(task, models):
    return _first(min(models, key=lambda m: m.cost(500_000, 250_000)), models)


def rules(task, models):
    """What many teams write by hand: hard kinds go to the strong model, small talk to the cheap one."""
    kind = _kind(task)
    if kind == "rewrite":
        return _first(models[len(models) // 2], models)
    return cheapest(task, models) if kind == "chat" else strongest(task, models)


@contextlib.asynccontextmanager
async def private_redis():
    """The learned route keeps its scores in Redis, so it gets one of its own that is thrown away."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen(["redis-server", "--bind", "127.0.0.1", "--port", str(port), "--save", "", "--loglevel", "warning"],
                               stdout=subprocess.DEVNULL)
    redis = Redis(port=port, decode_responses=True)
    try:
        for _ in range(100):
            with contextlib.suppress(RedisError):
                await redis.ping()
                break
            await asyncio.sleep(.05)
        yield redis
    finally:
        await redis.aclose()
        process.terminate()
        process.wait()


async def learned(train, test, models, good, *, repeats, vote_share, seed):
    """The gateway's own learner. It votes its way through the training tasks, then the scores are frozen.
    `good(task, model)` is True, False, or None if nobody knows. Returns one list of orders for each repeat."""
    settings = Settings()
    async with private_redis() as redis:
        store, places = Store(redis, settings), asyncio.Semaphore(16)

        async def once(n):
            async with places:
                return await play(n)

        async def play(n):
            rng, learner = random.Random(f"{seed}/{n}"), Learner(store, settings)
            learner.random = random.Random(f"{seed}/{n}/draws")
            team = Team(f"eval-{n}", 0, 0, 0, space=Space("", {}))
            for i, task in enumerate(rng.sample(train, len(train))):
                order = await learner.order(team, "eval", _kind(task), models, len(task.input) // 4, task.max_tokens)
                verdict = good(task, order[0])
                if verdict is not None and rng.random() < vote_share:
                    await learner.remember(f"{n}-{i}", team, "eval", _kind(task), order[0])
                    if not await learner.feedback(f"{n}-{i}", team, verdict):
                        raise RuntimeError("a vote was lost, so the comparison would be wrong")
            return [await learner.order(team, "eval", _kind(t), models, len(t.input) // 4, t.max_tokens) for t in test]
        return await asyncio.gather(*(once(n) for n in range(repeats)))
