"""Learns the cheapest model that is good enough, separately for each team and kind of task.

Thompson sampling: every model has a score made of its good and bad answers. For each request we
draw one plausible quality per model. Few answers means wide draws, so a little-known model gets
tried now and then; many answers means narrow draws, so the choice settles down.
"""
import json
import random
import re

from redis.exceptions import RedisError

from . import telemetry as tm

RULES = [
    ("code", re.compile(r"```|\b(code|function|python|java(script)?|sql|bug|stack trace|regex|api)\b", re.I)),
    ("maths", re.compile(r"\b(solve|calculate|equation|integral|probability|percent(age)?)\b|\d\s*[-+*/^=]\s*\d", re.I)),
    ("rewrite", re.compile(r"\b(summari[sz]e|translate|rewrite|rephrase|proofread|shorten)\b", re.I)),
]
KINDS = [k for k, _ in RULES] + ["chat"]
TRUSTED = (18.0, 1.0)  # the first model of a route starts with a good name
UNKNOWN = (1.0, 1.0)   # the others have to earn it


def kind_of(messages, asked=""):
    if asked in KINDS:
        return asked
    text = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")[:4000]
    return next((k for k, rx in RULES if rx.search(text)), "chat")


class Learner:
    def __init__(self, store, settings):
        self.r, self.script, self.s = store.r, store._learn, settings
        self.random = random.Random()

    @staticmethod
    def _key(team, route, kind, target_id):
        return f"learn:{{{team}}}:{route}:{kind}:{target_id}"

    async def scores(self, owner, route, kind, chain):
        async with self.r.pipeline(transaction=False) as p:
            for t in chain:
                p.hmget(self._key(owner, route, kind, t.id), "good", "bad")
            rows = await p.execute()
        return [(float(g or 0), float(b or 0)) for g, b in rows]

    async def order(self, team, route, kind, chain, tokens_in, tokens_out):
        try:
            scores = await self.scores(team.owner, route, kind, chain)
        except RedisError:
            tm.REDIS_ERRORS.labels("learn").inc()
            return chain  # the order written in the config is a safe default
        drawn = []
        for i, (t, (good, bad)) in enumerate(zip(chain, scores)):
            a, b = TRUSTED if i == 0 else UNKNOWN
            drawn.append((self.random.betavariate(a + good, b + bad), t.cost(tokens_in, tokens_out), t))
        floor = self.s.quality_floor
        good_enough = sorted((d for d in drawn if d[0] >= floor), key=lambda d: d[1])  # cheapest first
        others = sorted((d for d in drawn if d[0] < floor), key=lambda d: -d[0])       # then the best
        return [d[2] for d in good_enough + others]

    async def remember(self, request_id, team, route, kind, target):
        try:
            await self.r.set(f"feedback:{request_id}",
                             json.dumps([team.owner, route, kind, target.id]), ex=86400)
        except RedisError:
            tm.REDIS_ERRORS.labels("learn").inc()

    async def feedback(self, request_id, team, good) -> bool:
        key = f"feedback:{request_id}"
        raw = await self.r.get(key)
        if not raw or json.loads(raw)[0] != team.owner:
            return False
        if not await self.r.delete(key):  # someone else used it first: one vote per answer
            return False
        _, route, kind, target_id = json.loads(raw)
        await self.script(keys=[self._key(team.owner, route, kind, target_id)],
                          args=[int(good), self.s.memory])
        tm.FEEDBACK.labels(team.label if team.space.id else route, kind, team.label if team.space.id else target_id, "good" if good else "bad").inc()
        return True


async def owner_scores(learner, owner, route, chain, kinds):
    """All votes of one route, as rows for a table."""
    rows = []
    for kind in kinds:
        for target, (good, bad) in zip(chain, await learner.scores(owner, route, kind, chain)):
            if good + bad:
                rows.append({"team": owner, "route": route, "kind": kind, "target": target.id,
                             "good_share": round(good / (good + bad), 3), "votes": round(good + bad, 1)})
    return rows
