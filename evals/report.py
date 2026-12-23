"""Works out what each policy would have done with the recorded answers. No model is asked here."""
import hashlib
import json
import random
from collections import Counter, defaultdict

import numpy as np

from . import policies
from .dataset import split
from .grading import grade
from .runs import Mismatch

OUR_FAULT = ("lost", "cancelled")  # the run broke off, which says nothing about the model
SOURCES = {"simulation": "Replay of SIMULATED answers. This checks the method; it is not evidence about real models.",
           "live": "Replay of answers recorded from real providers."}


def _review_id(task, cell):
    return hashlib.sha256(f"{task.id}/{cell['target']}/{cell['text']}".encode()).hexdigest()[:16]


def to_review(log, data):
    """Answers for a person to judge, in random order and without the name of the model."""
    tasks = {t.id: t for t in data.tasks}
    rows = [{"id": _review_id(tasks[c["task"]], c), "question": tasks[c["task"]].input, "answer": c["text"], "good": None}
            for c in log.cells.values() if c["outcome"] == "ok" and tasks[c["task"]].method == "human"]
    random.Random(log.header["seed"]).shuffle(rows)
    return rows


def _walk(cells, order):
    """Asks in this order until somebody answers, and adds up everything on the way."""
    used, seen = None, []
    for target in order:
        cell = cells[target.id]
        seen.append(cell)
        if cell["outcome"] == "ok":
            used = cell
            break
    costs = [c["cost_micro"] for c in seen]
    return {"by": used and used["target"], "good": used["good"] if used else False, "tries": len(seen),
            "cost": None if None in costs else sum(costs),
            "ms": None if any(c["ms"] is None for c in seen) else sum(c["ms"] for c in seen),
            "in": sum(c["tokens_in"] or 0 for c in seen), "out": sum(c["tokens_out"] or 0 for c in seen)}


def _range(per_task, families, picks):
    """95% of the averages when whole families are drawn again and again. Tasks of one family are not independent."""
    names = sorted(set(families))
    groups = [np.array([v for v, f in zip(per_task, families) if f == n]) for n in names]
    sums, sizes = np.array([g.sum() for g in groups]), np.array([len(g) for g in groups])
    means = sums[picks].sum(axis=1) / sizes[picks].sum(axis=1)
    return [round(float(x), 4) for x in np.percentile(means, [2.5, 97.5])]


def _quality_range(per_task, families, picks):
    """If every task went the same way, drawing again shows no doubt at all. Then count each family as one trial."""
    edge = round(.025 ** (1 / len(set(families))), 4)
    if per_task.min() == 1:
        return [edge, 1.0]
    if per_task.max() == 0:
        return [0.0, round(1 - edge, 4)]
    return _range(per_task, families, picks)


async def build(log, data, *, repeats=200, vote_share=1.0, reviews=None, everything_in_test=False, extra=None):
    head = log.header
    if head["dataset"]["sha256"] != data.digest:
        raise Mismatch("this run was made with another version of the dataset")
    ids = [m["id"] for m in head["models"]]
    models = [_Model(m) for m in head["models"]]
    reviews = {r["id"]: r["good"] for r in reviews or () if isinstance(r.get("good"), bool)}

    cells, left_out = {}, 0
    for t in data.tasks:
        row = {i: log.cells.get((t.id, i)) for i in ids}
        if any(c is None or c["outcome"] in OUR_FAULT for c in row.values()):
            left_out += 1  # every policy must be able to choose any model, or the comparison is unfair
            continue
        cells[t.id] = {i: {**c, "good": _verdict(t, c, reviews)} for i, c in row.items()}
    ready = [t for t in data.tasks if t.id in cells]
    train, test = ([], ready) if everything_in_test else split(data.tasks, head["seed"])
    train, test = [t for t in train if t.id in cells], [t for t in test if t.id in cells]
    if not test:
        raise Mismatch("no task of the test half was answered by every model yet")

    good = lambda task, target: cells[task.id][target.id]["good"]
    orders = {"strongest": [[policies.strongest(t, models) for t in test]], "cheapest": [[policies.cheapest(t, models) for t in test]],
              "rules": [[policies.rules(t, models) for t in test]],
              "learned": await policies.learned(train, test, models, good, repeats=repeats, vote_share=vote_share, seed=head["seed"])}
    orders.update({name: [[policy(t, models) for t in test]] for name, policy in (extra or {}).items()})

    graded = [i for i, t in enumerate(test) if all(good(t, m) is not None or cells[t.id][m.id]["outcome"] != "ok" for m in models)]
    families = [test[i].family for i in graded]
    count = len(set(families))
    picks = np.random.default_rng(head["seed"]).integers(0, count, (4000, count)) if count else None
    out, quality = {}, {}
    for name, runs_ in orders.items():
        walks = [[_walk(cells[t.id], order) for t, order in zip(test, run)] for run in runs_]
        flat = [w for run in walks for w in run]
        known = all(w["cost"] is not None for w in flat)
        times = [w["ms"] for w in flat if w["ms"] is not None]
        q = quality[name] = np.array([np.mean([run[i]["good"] for run in walks]) for i in graded])
        by = defaultdict(list)
        for i, value in zip(graded, q):
            by[test[i].category].append(value)
        spent = sum(run[i]["cost"] for run in walks for i in graded) / len(walks) if known else None
        out[name] = {
            "tasks": len(test), "graded": len(graded),
            "quality": round(float(q.mean()), 4) if len(q) else None,
            "quality_range": _quality_range(q, families, picks) if len(q) else None,
            "quality_by_category": {k: round(float(np.mean(v)), 4) for k, v in sorted(by.items())},
            "completed": round(np.mean([w["by"] is not None for w in flat]).item(), 4),
            "first_try": round(np.mean([w["tries"] == 1 and w["by"] is not None for w in flat]).item(), 4),
            "usd_per_1000": round(np.mean([w["cost"] for w in flat]).item() / 1000, 6) if known else None,
            "usd_per_correct": round(spent / q.sum().item() / 1e6, 9) if known and len(q) and q.sum() else None,
            "unknown_cost": round(sum(w["cost"] is None for w in flat) / len(walks)),
            "tokens_in": round(sum(w["in"] for w in flat) / len(walks)), "tokens_out": round(sum(w["out"] for w in flat) / len(walks)),
            "p50_ms": round(np.percentile(times, 50).item()) if times else None, "p95_ms": round(np.percentile(times, 95).item()) if times else None,
            "models": {k: round(v / len(flat), 4) for k, v in sorted(Counter(w["by"] for w in flat if w["by"]).items())}}
    if graded:  # the same tasks for both, so the difference is known better than each value alone
        for name in out:
            gap = quality[name] - quality["strongest"]
            out[name]["quality_against_strongest"] = [round(float(gap.mean()), 4), *_range(gap, families, picks)]
    return json.loads(json.dumps({
        "source": head["source"], "dataset": {**head["dataset"], "reviewed_by": data.about.get("reviewed_by", [])}, "models": head["models"], "seed": head["seed"],
        "split": {"train": len(train), "test": len(test), "test_families": len({t.family for t in test}), "left_out": left_out,
                  "waiting_for_review": len(test) - len(graded)},
        "learned": {"repeats": repeats, "vote_share": vote_share}, "policies": out}))


class _Model:
    """A model of a recorded run: enough to compare prices, and no way to call it."""

    def __init__(self, m):
        self.id, self.input_per_m, self.output_per_m = m["id"], m["input_per_m"], m["output_per_m"]

    def cost(self, tokens_in, tokens_out):
        return tokens_in * self.input_per_m + tokens_out * self.output_per_m


def _verdict(task, cell, reviews):
    if cell["outcome"] != "ok":
        return False
    return reviews.get(_review_id(task, cell)) if task.method == "human" else grade(task, cell["text"])


def text(r) -> str:
    show = lambda v, f: "unknown" if v is None else format(v, f)
    s = r["split"]
    lines = [SOURCES[r["source"]],
             f"Dataset {r['dataset']['name']} {r['dataset']['version']}, seed {r['seed']}. Learned from {s['train']} tasks, tested on {s['test']} others "
             f"({s['test_families']} families). {s['waiting_for_review']} wait for a person, {s['left_out']} left out.", "",
             f"{'policy':<11}{'quality':>8}{'95% range':>17}{'answered':>10}{'USD/1000':>10}{'USD/correct':>13}{'p50 ms':>8}{'p95 ms':>8}"]
    for name, p in r["policies"].items():
        span = "" if p["quality_range"] is None else "{:.1%} to {:.1%}".format(*p["quality_range"])
        lines.append(f"{name:<11}{show(p['quality'], '.1%'):>8}{span:>17}{p['completed']:>10.1%}{show(p['usd_per_1000'], '.4f'):>10}"
                     f"{show(p['usd_per_correct'], '.7f'):>13}{show(p['p50_ms'], 'd'):>8}{show(p['p95_ms'], 'd'):>8}")
    if not r["dataset"]["reviewed_by"]:
        lines += ["", "Nobody has reviewed this dataset yet."]
    return "\n".join(lines)
