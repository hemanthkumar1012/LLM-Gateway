"""Pretend models. The table below decides how often each one is right, so a result with them shows
that the method works. It says nothing about real models."""
import json
import random
from contextlib import asynccontextmanager
from types import SimpleNamespace

from gateway import providers
from gateway.config import Provider, Target

from .grading import sample_answer

SOMEWHERE = Provider("simulated", "openai", "http://simulated.invalid")
MODELS = [Target(SOMEWHERE, "strong", 1.5, 7.5), Target(SOMEWHERE, "middle", .3, 2.5), Target(SOMEWHERE, "small", .1, .4)]
RIGHT = {"coding": (.96, .75, .40), "maths": (.95, .65, .35), "extraction": (.98, .95, .80),
         "summarization": (.98, .94, .85), "support": (.98, .96, .92)}
HARDER = {"easy": .5, "medium": 1.0, "hard": 1.6}  # multiplies the chance of a mistake
TYPICAL_MS = (900, 500, 250)


class Simulated:
    def __init__(self, tasks, seed=7, no_usage=0.0, malformed=0.0, broken=0.0):
        self.tasks, self.seed = {t.id: t for t in tasks}, seed
        self.faults = {"no_usage": no_usage, "malformed": malformed, "broken": broken}

    def _reply(self, task, target, rng):
        def happens(name):
            share = self.faults[name]
            return rng.random() < (share.get(target.id, 0) if isinstance(share, dict) else share)
        if happens("broken"):
            return 500, b"{}"
        if happens("malformed"):
            return 200, b'{"choices": [{"mess'
        rank = [m.id for m in MODELS].index(target.id)
        luck = random.Random(f"{self.seed}/{task.id}").random()  # shared, so a weaker model is not right by chance alone
        right = luck > (1 - RIGHT[task.category][rank]) * HARDER[task.difficulty]
        text = sample_answer(task) if right or task.method == "human" else "I am not sure."
        body = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
        if not happens("no_usage"):
            body["usage"] = {"prompt_tokens": len(task.input) // 4 + 8, "completion_tokens": len(text) // 4 + 1}
        return 200, json.dumps(body).encode()

    async def call(self, target, request):
        """Goes through the gateway's own adapter; only the network is replaced."""
        task = self.tasks[request["task"]]
        rng = random.Random(f"{self.seed}/{task.id}/{target.id}")
        status, raw = self._reply(task, target, rng)

        async def read():
            return raw

        @asynccontextmanager
        async def send(url, headers, body):
            yield SimpleNamespace(status_code=status, headers={}, read=read)
        chunk = await providers.complete(SimpleNamespace(send=send), target, request)
        return chunk, round(TYPICAL_MS[[m.id for m in MODELS].index(target.id)] * rng.lognormvariate(0, .35))
