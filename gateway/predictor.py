"""Guesses, before a call, how likely each model is to answer this request well.

evals/train.py makes the file with the weights. Here it is only used, in plain Python, so the gateway
needs no machine learning package. The features are written once, in this file, for training and for
live use: two versions would drift apart without anybody noticing.
"""
import hashlib
import json
import logging
import math
import re
from bisect import bisect_right

from redis.exceptions import RedisError

from . import telemetry as tm
from .learner import KINDS, kind_of
from .releases import Release, Releases, compare

log = logging.getLogger("gateway")
STILL_TRUSTED = 5   # so many good calls are assumed, so that one failure does not condemn a provider
MOVED = 0.25        # the usual limit of the population stability index for "this is other traffic"
ENOUGH = 200        # requests before drift is judged


def features(messages, max_tokens, tools=False):
    """Only what is known before the call. Nothing here comes from an answer, a reference or a category."""
    text = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")[:8000]
    words, size, kind = text.split(), len(text) or 1, kind_of(messages)
    return {
        "log_chars": math.log1p(len(text)), "log_words": math.log1p(len(words)), "lines": min(text.count("\n") + 1, 40),
        "word_length": sum(map(len, words)) / len(words) if words else 0,
        "digits": sum(c.isdigit() for c in text) / size, "numbers": min(len(re.findall(r"\d+(?:\.\d+)?", text)), 40),
        "capitals": sum(c.isupper() for c in text) / size, "not_ascii": sum(ord(c) > 127 for c in text) / size,
        "code_block": float("```" in text), "json": float(bool(re.search(r"\bjson\b", text, re.I))), "sql": float(bool(re.search(r"\bselect\b.+\bfrom\b", text, re.I | re.S))),
        "short_answer": float(bool(re.search(r"\b(only|just) (the|that|a|one|yes|by|with)\b|\bJSON only\b", text, re.I))),
        "options": float(len(re.findall(r"\bor\b", text)) > 0), "conditions": min(len(re.findall(r"\b(if|but|not|unless|except|without|still|already|instead)\b", text, re.I)), 10),
        "percent": float("%" in text), "question": float("?" in text), "log_max_tokens": math.log1p(max_tokens),
        "turns": min(len(messages), 20), "system": float(any(m["role"] == "system" for m in messages)), "tools": float(tools),
        **{f"kind_{k}": float(k == kind) for k in KINDS}}


def _tree(node, row):
    while "leaf" not in node:
        # Missing values do not occur: every feature is always written.
        node = node["yes"] if row[node["at"]] <= node["split"] else node["no"]
    return node["leaf"]


def _sigmoid(x):
    return 1 / (1 + math.exp(-x)) if x >= 0 else math.exp(x) / (1 + math.exp(x))


class Predictor:
    def __init__(self, data):
        if data.get("schema") != 1:
            raise ValueError("this gateway cannot read this kind of model file")
        self.data, self.names, self.floor = data, data["features"], data["floor"]
        self.id = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]
        ready = set(features([{"role": "user", "content": "x"}], 1))
        if set(self.names) != ready:
            raise ValueError("the model file was trained with other features; train it again")

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls(json.load(f))

    def raw(self, target_id, row):
        m = self.data["targets"][target_id]
        if m["type"] == "constant":
            return m["value"]
        if m["type"] == "logistic":
            return m["bias"] + sum(w * (x - a) / s for w, x, a, s in zip(m["weights"], row, m["mean"], m["scale"]))
        return sum(_tree(t, row) for t in m["trees"])

    def chance(self, target_id, row):
        slope, shift = self.data["targets"][target_id]["calibration"]
        return _sigmoid(slope * self.raw(target_id, row) + shift)

    def order(self, found, chain, tokens_in, tokens_out, health=None):
        """The cheapest model that is likely enough to be right goes first. If none is, or a model is unknown
        to the file, the order written in the config stays: its first model is the one people trust.
        Returns (order, chances, confident)."""
        row = [found[n] for n in self.names]
        chances = {t.id: self.chance(t.id, row) * (health or {}).get(t.id, 1) for t in chain if t.id in self.data["targets"]}
        likely = [t for t in chain if chances.get(t.id, 0) >= self.floor]
        if not likely:
            return list(chain), chances, False
        best = min(likely, key=lambda t: t.cost(tokens_in, tokens_out))
        return [best] + [t for t in chain if t is not best], chances, True


def stability(expected, seen):
    """Population stability index: 0 = the same mix, above 0.25 = clearly other traffic."""
    total = sum(seen)
    parts = [(max(e, 1e-3), max(s / total, 1e-3)) for e, s in zip(expected, seen)]
    return sum((s - e) * math.log(s / e) for e, s in parts)


class Pilot:
    """Runs the predictor next to normal traffic. Shadow: it only writes down what it would have done, and no
    extra call is ever made. Canary: a share of the requests follows it, until the numbers say stop."""

    def __init__(self, store, settings, predictor):
        self.store, self.r, self.s, self.predictor = store, store.r, settings, predictor
        self.trials = {route: Release(f"predictor-{predictor.id}-{route}", route, None, share, int(settings.predict_slow_s * 1000))
                       for route, share in settings.predict_canary.items()}
        self.releases = Releases(store, self._verdict)

    async def _verdict(self, trial, state, checks):
        if state == "worse":
            tm.ROLLBACKS.labels(trial.route_id).inc()
            log.warning("the predictor was taken off route %s", trial.route_id)

    def covers(self, route):
        return route in self.s.predict_shadow or route in self.trials

    def _key(self, route):
        return f"predict:{{{self.predictor.id}:{route}}}"

    async def choose(self, route, req, chain, tokens_in, user, health):
        """Returns (order, trial arm, note). The note is kept until the vote for this answer comes."""
        found = features(req["messages"], req["max_tokens"], bool(req.get("tools")))
        order, chances, confident = self.predictor.order(found, chain, tokens_in, req["max_tokens"], health)
        trial, arm = self.trials.get(route), None
        if trial and not await self.releases.stopped(trial.id):
            arm = self.releases.pick(trial, user)
        key = self._key(route)
        async with self.r.pipeline(transaction=False) as p:
            p.hincrby(key, "requests", 1)
            p.hincrby(key, "unsure", int(not confident))
            p.hincrby(key, "same_choice", int(order[0].id == chain[0].id))
            p.hincrby(key, "saved", chain[0].cost(tokens_in, req["max_tokens"]) - order[0].cost(tokens_in, req["max_tokens"]))
            for name, bins in self.predictor.data["bins"].items():
                p.hincrby(key, f"bin:{name}:{bisect_right(bins['edges'], found[name])}", 1)
            p.expire(key, 30 * 86400)
            await p.execute()
        return (order if arm == "new" else chain), arm, {"chances": chances, "kind": kind_of(req["messages"])}

    async def finished(self, route, arm, status, attempts, cost):
        await self.releases.record(self.trials[route], arm, status, attempts, cost)

    async def remember(self, request_id, team, route, arm, note, target):
        """Before the answer leaves, because a vote can come at once."""
        try:
            if arm:
                await self.releases.remember(request_id, team, self.trials[route], arm)
            if target.id in note["chances"]:
                await self.r.set(f"predicted:{request_id}", json.dumps([team.owner, route, note["kind"], target.id, note["chances"][target.id]]), ex=86400)
        except RedisError:
            tm.REDIS_ERRORS.labels("predict").inc()

    async def vote(self, request_id, team, good):
        note = f"predicted:{request_id}"
        raw = await self.r.get(note)
        mine = bool(raw) and json.loads(raw)[0] == team.owner and bool(await self.r.delete(note))  # one vote per answer
        if mine:
            _, route, kind, target_id, chance = json.loads(raw)
            key = self._key(route)
            async with self.r.pipeline(transaction=False) as p:
                for name in (f"vote:{target_id}", f"kind:{kind}"):
                    p.hincrby(key, f"{name}:n", 1)
                    p.hincrby(key, f"{name}:good", int(good))
                    p.hincrbyfloat(key, f"{name}:expected", chance)
                await p.execute()
        return await self.releases.vote(request_id, team, good, self.trials.values()) or mine

    async def state(self):
        out = {"model": self.predictor.id, "trained": self.predictor.data["training"], "floor": self.predictor.floor, "routes": {}}
        for route in sorted({*self.s.predict_shadow, *self.trials}):
            raw = await self.r.hgetall(self._key(route))
            n, votes, bins = int(raw.get("requests", 0)), {}, self.predictor.data["bins"]
            for field, value in raw.items():
                if field.startswith(("vote:", "kind:")):
                    name, what = field.rsplit(":", 1)
                    votes.setdefault(name, {})[what] = float(value)
            drift = {name: round(stability(b["shares"], [int(raw.get(f"bin:{name}:{i}", 0)) for i in range(len(b["shares"]))]), 3)
                     for name, b in bins.items()} if n >= ENOUGH else {}
            row = {"requests": n, "unsure": int(raw.get("unsure", 0)), "same_choice": int(raw.get("same_choice", 0)),
                   "would_save_usd": int(raw.get("saved", 0)) / 1e6, "drift": drift, "moved": sorted(k for k, v in drift.items() if v > MOVED),
                   "votes": {k: {"votes": int(v["n"]), "good_share": round(v["good"] / v["n"], 3), "expected_share": round(v["expected"] / v["n"], 3)}
                             for k, v in sorted(votes.items())}}
            # Few people vote, and the unhappy ones vote more. Without this number the shares above look surer than they are.
            row["voted_share"] = round(sum(v["n"] for k, v in votes.items() if k.startswith("vote:")) / n, 3) if n else None
            if trial := self.trials.get(route):
                counts = await self.releases.counts(trial.id)
                state, checks = compare(counts)
                row["canary"] = {"share": trial.share, "state": "taken off" if await self.releases.stopped(trial.id) else state,
                                 "counts": counts, "checks": [{"what": c["title"], "verdict": c["verdict"]} for c in checks]}
            out["routes"][route] = row
        return out


async def health_of(store, chain):
    """Share of good answers among the last calls, which the breaker remembers anyway."""
    try:
        async with store.r.pipeline(transaction=False) as p:
            for t in chain:
                p.hmget(f"cb:{t.key}", "last", "open_until")
            rows = await p.execute()
    except RedisError:
        return {}
    return {t.id: 0.0 if open_until else ((last or "").count("1") + STILL_TRUSTED) / (len(last or "") + STILL_TRUSTED)
            for t, (last, open_until) in zip(chain, rows)}
