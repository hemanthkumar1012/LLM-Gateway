"""Safe releases: a new model gets a small share of the traffic and is compared with the old one.

The gateway looks at the numbers after every request. An ordinary significance test is wrong for
that: look often enough, and luck alone will look like proof. So the ranges here are "anytime
valid": the chance that the true rate is EVER outside them is at most RISK, however often we look.
"""
import json
import math
import random
from dataclasses import dataclass

RISK = 0.05        # for each comparison, over the whole life of a release
MARGIN = 0.05      # "as good as" means at most 5 points worse
ARMS = ("old", "new")
CHECKS = {"failed": ("Failed", "n"), "slow": ("Slow", "n"), "poor": ("Poor votes", "votes")}


@dataclass(frozen=True)
class Release:
    id: str
    route_id: str
    target: object
    share: float      # 0.1 = one request in ten
    slow_ms: int


def true_range(bad, total, risk=RISK / 2):
    """The rates that are still believable after `bad` of `total`.

    A betting argument (Robbins, 1970). Someone bets against the claim "the true rate is p" with a
    fair game that starts at 1 coin. If p is true, the chance of ever reaching 1/risk coins is at
    most `risk`. So every p whose opponent has become that rich is thrown out.
    """
    if not total:
        return 0.0, 1.0
    good = total - bad
    mixed = math.lgamma(bad + .5) + math.lgamma(good + .5) - math.lgamma(total + 1) - math.log(math.pi)
    limit = math.log(1 / risk)

    def thrown_out(p):
        return mixed - (bad * math.log(p) if bad else 0) - (good * math.log1p(-p) if good else 0) > limit

    def edge(outside, inside):
        for _ in range(30):
            middle = (outside + inside) / 2
            outside, inside = (middle, inside) if thrown_out(middle) else (outside, middle)
        return inside
    seen = bad / total
    return (edge(0.0, seen) if bad else 0.0), (edge(1.0, seen) if good else 1.0)


def compare(counts):
    """counts = {"old": {"n":..,"failed":..,"slow":..,"votes":..,"poor":..}, "new": {...}}"""
    checks = []
    for key, (title, total) in CHECKS.items():
        rows = {}
        for arm in ARMS:
            c = counts[arm]
            low, high = true_range(c[key], c[total])
            rows[arm] = {"bad": c[key], "total": c[total], "rate": c[key] / c[total] if c[total] else None,
                         "low": low, "high": high}
        old, new = rows["old"], rows["new"]
        if new["low"] > old["high"]:
            verdict = "worse"
        elif old["total"] and new["total"] and new["high"] <= old["low"] + MARGIN:
            verdict = "as_good"
        elif key == "poor" and not (old["total"] or new["total"]):
            verdict = "no_votes"
        else:
            verdict = "unsure"
        checks.append({"key": key, "title": title, **rows, "verdict": verdict})
    worse = [c for c in checks if c["verdict"] == "worse"]
    if worse:
        return "worse", checks
    return ("ready" if all(c["verdict"] in ("as_good", "no_votes") for c in checks) else "running"), checks


def reason(checks):
    c = next(c for c in checks if c["verdict"] == "worse")
    what = {"failed": "failed", "slow": "were slow", "poor": "got a poor vote"}[c["key"]]
    return f"{c['new']['rate']:.0%} of its answers {what}, against {c['old']['rate']:.0%} for the old line"


class Releases:
    def __init__(self, store, on_verdict):
        self.r, self.on_verdict = store.r, on_verdict

    @staticmethod
    def _key(release_id):
        return f"release:{{{release_id}}}"

    async def stopped(self, release_id):
        """Other gateways learn of a rollback here, before their cached settings run out."""
        return await self.r.exists(self._key(release_id) + ":worse")

    @staticmethod
    def pick(release, user):
        """The same user always gets the same line. Requests without a user are drawn at random."""
        draw = random.Random(f"{release.id}:{user}").random() if user else random.random()
        return "new" if draw < release.share else "old"

    @staticmethod
    def chain(release, arm, chain):
        """The new line goes first and the old route stays behind it, so its failures cost nobody an answer."""
        return [release.target] + [t for t in chain if t.id != release.target.id] if arm == "new" else chain

    async def counts(self, release_id):
        raw = await self.r.hgetall(self._key(release_id))
        return {arm: {k: int(raw.get(f"{arm}:{k}", 0)) for k in ("n", "failed", "slow", "votes", "poor", "ms", "cost")}
                for arm in ARMS}

    async def _add(self, release_id, arm, **amounts):
        key = self._key(release_id)
        async with self.r.pipeline() as p:
            for name, amount in amounts.items():
                if amount:
                    p.hincrby(key, f"{arm}:{name}", int(amount))
            p.expire(key, 60 * 86400)
            await p.execute()

    async def record(self, release, arm, status, attempts, cost):
        first = attempts[0] if attempts else None
        if not first or first["outcome"] in ("busy", "cancelled", "still_checking") or status in ("client_left", "internal_error"):
            return  # says nothing about the model
        fine = first["outcome"] in ("ok", "overtaken") and status == "ok"
        slow = first["outcome"] == "overtaken" or first["ms"] > release.slow_ms
        await self._add(release.id, arm, n=1, failed=not fine, slow=fine and slow, ms=first["ms"] if fine else 0, cost=cost)
        await self.judge(release)

    async def judge(self, release):
        state, checks = compare(await self.counts(release.id))
        if state != "running" and await self.r.set(f"{self._key(release.id)}:{state}", 1, nx=True, ex=60 * 86400):
            await self.on_verdict(release, state, checks)  # the first gateway to see it acts on it

    # ---- votes
    async def remember(self, request_id, team, release, arm):
        await self.r.set(f"vote:{request_id}", json.dumps([team.owner, release.id, arm]), ex=86400)

    async def vote(self, request_id, team, good, running=None):
        key = f"vote:{request_id}"
        raw = await self.r.get(key)
        if not raw or json.loads(raw)[0] != team.owner or not await self.r.delete(key):
            return False
        _, release_id, arm = json.loads(raw)
        await self._add(release_id, arm, votes=1, poor=not good)
        for release in team.space.releases.values() if running is None else running:
            if release.id == release_id:
                await self.judge(release)
        return True
