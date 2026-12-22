"""Predicts how a route would behave with other lines, another order, or with hedging.

Nothing is guessed: every call that a line has answered, failed or been skipped for is in the
request log. The planner draws from those records and plays the gateway's own rules on them.

Three things that are easy to get wrong:
- Outages hit many requests at once. Failures are drawn from the same minute for all lines, so a bad
  minute stays a bad minute, instead of being spread thinly over the week.
- A call that was overtaken by a hedge has no end time. Leaving it out would make slow lines look
  fast. It counts as "at least this long" (Kaplan and Meier, 1958).
- All designs are compared on the same draws, so a difference between two designs is not luck of the draw.
"""
from collections import defaultdict
from dataclasses import dataclass
from itertools import permutations

import numpy as np

DRAWS = 3000
MAX_LINES, MAX_DEPTH = 5, 3
ENOUGH = 30           # below this, a line's numbers are only a hint
STILL_RUNNING = ("overtaken", "cancelled", "still_checking")
SKIPPED = ("breaker_open", "busy")


@dataclass
class Line:
    id: str
    usd: float         # one average answer
    usd_prompt: float  # the prompt alone, for a call that lost a race


@dataclass
class Rules:
    """The settings of the gateway that decide what happens."""
    attempt_timeout_ms: float
    deadline_ms: float
    hedge_min_ms: float
    hedge_ratio: float


def survival_times(ended, running, u):
    """Draws answer times. `ended` are finished calls, `running` were stopped while still going."""
    times = np.concatenate([ended, running])
    done = np.concatenate([np.ones(len(ended)), np.zeros(len(running))])
    order = np.lexsort((-done, times))
    times, done = times[order], done[order]
    left = np.cumprod(1 - done / np.arange(len(times), 0, -1))
    at = np.searchsorted(-left, -(1 - u), side="left")  # the first time when at most this share is still running
    return times[np.minimum(at, len(times) - 1)]


class Evidence:
    """What the log says about each line, by minute."""

    def __init__(self, rows, ids):
        self.minutes = [r["at_ms"] // 60000 for r in rows if r["main"]] or [r["at_ms"] // 60000 for r in rows]
        self.calls = {i: defaultdict(lambda: [0, 0, 0]) for i in ids}  # minute -> answered or running, failed, skipped
        self.ended, self.running, self.failed = ({i: [] for i in ids} for _ in range(3))
        for r in rows:
            for name, outcome, ms, _ in r["attempts"]:
                if name not in self.calls or outcome == "deadline":
                    continue
                kind = 2 if outcome in SKIPPED else 0 if outcome == "ok" or outcome in STILL_RUNNING else 1
                self.calls[name][r["at_ms"] // 60000][kind] += 1
                if kind < 2:
                    (self.failed if kind else self.ended if outcome == "ok" else self.running)[name].append(ms)

    def draw(self, line, minutes, u, rules):
        """Returns three arrays: was the line skipped, did it answer, and after how many ms."""
        name, n = line.id, len(minutes)
        if not self.ended[name]:
            return np.zeros(n, bool), np.zeros(n, bool), np.full(n, rules.attempt_timeout_ms)
        ok, bad, skipped = np.sum(list(self.calls[name].values()), axis=0)
        usual_fail = bad / (ok + bad)
        # 40 answers without a failure do not prove 100%. Half a failure is added, which hardly matters
        # for 3000 calls and keeps a line that is not well known from being trusted alone.
        doubt = .5 / (ok + bad + 1)
        fail, skip = {}, {}
        for m in set(minutes.tolist()):
            o, b, s = self.calls[name].get(m, (0, 0, 0))
            fail[m] = doubt + (b + 2 * usual_fail) / (o + b + 2)  # few calls in this minute: lean towards the usual rate
            skip[m] = s / (o + b + s) if s else 0
        is_skipped = u[0] < np.array([skip[m] for m in minutes.tolist()])
        works = u[1] >= np.array([fail[m] for m in minutes.tolist()])
        ms = survival_times(np.array(self.ended[name], float), np.array(self.running[name], float), u[2])
        if self.failed[name]:
            times = np.sort(self.failed[name])
            ms = np.where(works, ms, times[(u[2] * len(times)).astype(int)])
        return is_skipped, works & ~is_skipped, np.where(is_skipped, 0, ms)


def play(order, hedge, draws, lines, delays, rules, luck):
    """Runs all draws through one design at once."""
    n = len(luck)
    clock, done, usd, extra = np.zeros(n), np.zeros(n, bool), np.zeros(n), np.zeros(n)
    rest = list(order)
    if hedge and len(order) > 1:
        first, second, rest = order[0], order[1], order[2:]
        (_, ok1, ms1), (_, ok2, ms2) = draws[first], draws[second]
        slow = ms1 > delays[first]
        # The gateway allows hedges for a small share of the requests only.
        race = slow & (luck < rules.hedge_ratio / max(slow.mean(), 1e-9))
        after_failure = ~ok1 & ~race
        start = np.where(race, delays[first], ms1)
        end2 = start + ms2
        both = race | after_failure
        first_wins = ok1 & (~both | ~ok2 | (ms1 <= end2))
        second_wins = both & ok2 & ~first_wins
        clock = np.where(first_wins, ms1, np.where(second_wins, end2, np.where(both, np.maximum(ms1, end2), ms1)))
        done = first_wins | second_wins
        usd += np.where(first_wins, lines[first].usd, 0) + np.where(second_wins, lines[second].usd, 0)
        usd += np.where(race & first_wins, lines[second].usd_prompt, 0) + np.where(race & second_wins & ok1, lines[first].usd_prompt, 0)
        extra += race
    for i in rest:
        _, ok, ms = draws[i]
        clock = np.where(done, clock, clock + ms)
        usd += np.where(~done & ok, lines[i].usd, 0)
        done = done | ok
    return clock, done & (clock <= rules.deadline_ms), usd, extra


def plan(lines, rows, current, rules, within_ms, down=(), seed=1):
    """Scores every useful design. `rows` are log rows with at_ms, attempts and main (is it this route?).
    `current` is (order, hedge). `down` names lines that are imagined to be dead."""
    rng, ids = np.random.default_rng(seed), [x.id for x in lines]
    evidence = Evidence(rows, ids)
    known = [i for i, x in enumerate(ids) if evidence.ended[x]]
    seen = [{"id": x.id, "answered": len(evidence.ended[x.id]), "failed": len(evidence.failed[x.id]),
             "usd_per_1000": 1000 * x.usd, "enough": len(evidence.ended[x.id]) + len(evidence.failed[x.id]) >= ENOUGH,
             "median_ms": float(np.median(evidence.ended[x.id])) if evidence.ended[x.id] else None} for x in lines]
    if not known:
        return {"lines": seen, "designs": [], "current": None}
    minutes = rng.choice(np.array(evidence.minutes), DRAWS)
    draws, delays = {}, {}
    for i in known:
        skipped, ok, ms = evidence.draw(lines[i], minutes, rng.random((3, DRAWS)), rules)
        if ids[i] in down:  # its breaker is open, so it costs no time
            ok, ms = np.zeros(DRAWS, bool), np.zeros(DRAWS)
        draws[i] = skipped, ok, np.minimum(ms, rules.attempt_timeout_ms)
        delays[i] = max(rules.hedge_min_ms, 1.5 * float(np.quantile(evidence.ended[ids[i]], .9)))
    luck = rng.random(DRAWS)
    now = (tuple(i for i in current[0] if i in known), current[1])
    orders = {p for size in range(1, MAX_DEPTH + 1) for p in permutations(known[:MAX_LINES], size)}
    designs = {(p, h) for p in orders for h in ((False, True) if len(p) > 1 else (False,))}
    if now[0]:
        designs.add(now)
    found = []
    for order, hedge in sorted(designs):
        clock, answered, usd, extra = play(order, hedge, draws, lines, delays, rules, luck)
        times = clock[answered]
        p50, p95, p99 = np.quantile(times, (.5, .95, .99)) if len(times) else (None,) * 3
        found.append({"order": list(order), "hedge": hedge, "answered": float(answered.mean()),
                      "good": float((answered & (clock <= within_ms)).mean()), "p50": p50 and float(p50),
                      "p95": p95 and float(p95), "p99": p99 and float(p99), "usd_per_1000": float(1000 * usd.mean()),
                      "extra_calls": float(extra.mean())})
    return {"lines": seen, "designs": found,
            "current": next((i for i, d in enumerate(found) if (tuple(d["order"]), d["hedge"]) == now), None)}
