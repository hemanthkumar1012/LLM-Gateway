"""How often does each method raise a false alarm, and how fast does it catch a bad model?

Both methods look after every request to the new line. The usual method is a two-proportion z-test at 5%.
Run: python bench/releases.py   (about a minute, no servers needed)
"""
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from gateway.releases import true_range  # noqa: E402

RUNS, LOOKS, OLD_PER_NEW = 400, 2000, 4  # 20% of the traffic goes to the new line


def usual(bad_new, n_new, bad_old, n_old):
    pooled = (bad_new + bad_old) / (n_new + n_old)
    spread = math.sqrt(pooled * (1 - pooled) * (1 / n_new + 1 / n_old))
    return n_new >= 10 and spread > 0 and (bad_new / n_new - bad_old / n_old) / spread > 1.96


def ours(bad_new, n_new, bad_old, n_old):
    return bad_new / n_new > bad_old / n_old and true_range(bad_new, n_new)[0] > true_range(bad_old, n_old)[1]


def alarms(method, old_rate, new_rate, seed):
    rng, found = random.Random(seed), []
    for _ in range(RUNS):
        bad_new = bad_old = 0
        for n in range(1, LOOKS + 1):
            bad_new += rng.random() < new_rate
            bad_old += sum(rng.random() < old_rate for _ in range(OLD_PER_NEW))
            if method(bad_new, n, bad_old, n * OLD_PER_NEW):
                found.append(n)
                break
    return {"stopped": round(len(found) / RUNS, 4), "typical_requests": sorted(found)[len(found) // 2] if found else None}


results = {"runs": RUNS, "looks": LOOKS, "cases": []}
for title, old, new in (("Same quality, 2% fail", .02, .02), ("Fails 5% instead of 2%", .02, .05),
                        ("Fails 10% instead of 2%", .02, .10), ("Fails half the time", .02, .50)):
    row = {"title": title, "usual": alarms(usual, old, new, 1), "ours": alarms(ours, old, new, 1)}
    results["cases"].append(row)
    print(row)
(ROOT / "bench" / "releases.json").write_text(json.dumps(results, indent=2) + "\n")
