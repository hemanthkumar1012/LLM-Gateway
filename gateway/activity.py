"""The last few thousand requests, kept in a Redis stream for the monitoring page.
Only numbers and names are stored, never prompts or answers."""
import json
import time
from collections import Counter

from .router import NOT_A_FAILURE

KEEP = 5000


def middle(values, share):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * share))] if values else None


class Activity:
    def __init__(self, redis):
        self.r = redis

    async def add(self, **request):
        await self.r.xadd("activity", {"d": json.dumps(request)}, maxlen=KEEP, approximate=True)

    async def summary(self, minutes, step):
        now = int(time.time())
        first = (now // step + 1) * step - minutes * 60  # the last bucket is the one still filling
        rows = [(int(id_.split("-")[0]) // 1000, json.loads(data["d"]))
                for id_, data in await self.r.xrange("activity", min=first * 1000)]
        buckets = [{"start": first + i * step, "answered": Counter(), "refused": 0, "failed": 0, "times": []}
                   for i in range(minutes * 60 // step)]
        targets, totals = {}, Counter()
        for at, r in rows:
            b = buckets[min(len(buckets) - 1, (at - first) // step)]
            totals["requests"] += 1
            totals["spent"] += r["cost"]
            totals["saved"] += r["saved"]
            if r["status"] == "ok":
                b["answered"][r["target"]] += 1
                b["times"].append(r["ms"])
                totals["answered"] += 1
                totals["rescued"] += r["rescued"]
            elif r["status"] in ("rate_limit_exceeded", "budget_exceeded", "bad_request"):
                b["refused"] += 1
                totals["refused"] += 1
            else:
                b["failed"] += 1
                totals["failed"] += 1
            for name, outcome, ms in r["attempts"]:
                t = targets.setdefault(name, {"answered": 0, "failed": 0, "skipped": 0, "times": []})
                if outcome == "ok":
                    t["answered"] += 1
                    t["times"].append(ms)
                elif outcome in ("breaker_open", "busy"):
                    t["skipped"] += 1
                elif outcome not in NOT_A_FAILURE:
                    t["failed"] += 1
        for b in buckets:
            times = b.pop("times")
            b.update(answered=dict(b["answered"]), median_ms=middle(times, .5), p95_ms=middle(times, .95))
        return {"step": step, "buckets": buckets,
                "totals": {**{k: totals[k] for k in ("requests", "answered", "rescued", "refused", "failed")},
                           "spent_usd": totals["spent"] / 1e6, "saved_usd": totals["saved"] / 1e6},
                "targets": [{"id": name, "answered": t["answered"], "failed": t["failed"], "skipped": t["skipped"],
                             "median_ms": middle(t["times"], .5)} for name, t in sorted(targets.items())]}
