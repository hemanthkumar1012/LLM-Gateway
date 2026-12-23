"""Trains the router on a recorded run: python -m evals train RUN --dataset FILE --out model.json

One question for each model: will it answer this request well? Two kinds of classifier are tried.
Everything is decided on the training half, with whole families held out, before the test half is
looked at once. Needs requirements-ml.txt; the gateway only needs the file that comes out.
"""
import json
from collections import defaultdict

import numpy as np

from gateway.predictor import Predictor, features

from .collect import request_for
from .dataset import split
from .report import _verdict, _walk, build, _Model
from .runs import Mismatch

FLOOR, FOLDS, BINS = .85, 5, 5


def _row(task):
    return features(request_for(task)["messages"], task.max_tokens)


def _logistic(seed):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=2000, random_state=seed))


def _trees(seed):
    from lightgbm import LGBMClassifier
    return LGBMClassifier(n_estimators=60, num_leaves=7, learning_rate=.08, min_child_samples=20, subsample=1.0,
                          reg_lambda=5.0, random_state=seed, n_jobs=1, deterministic=True, force_row_wise=True, verbose=-1)


KINDS = {"logistic": _logistic, "lightgbm": _trees}


def _raw(kind, model, x):
    return model.decision_function(x) if kind == "logistic" else model.predict(x, raw_score=True)


def _calibrate(raw, y):
    """Turns a score into a chance (Platt). Fitted on scores of tasks that the model had not seen."""
    from sklearn.linear_model import LogisticRegression
    fit = LogisticRegression(C=1.0).fit(raw.reshape(-1, 1), y)
    return [float(fit.coef_[0][0]), float(fit.intercept_[0])] if fit.coef_[0][0] > 0 else [0.0, float(np.log(y.mean() / (1 - y.mean())))]


def _export(kind, model, names):
    if kind == "logistic":
        scale, fit = model[0], model[1]
        return {"type": "logistic", "weights": fit.coef_[0].tolist(), "bias": float(fit.intercept_[0]), "mean": scale.mean_.tolist(), "scale": scale.scale_.tolist()}

    def node(n):
        if "leaf_value" in n:
            return {"leaf": n["leaf_value"]}
        return {"at": n["split_feature"], "split": n["threshold"], "yes": node(n["left_child"]), "no": node(n["right_child"])}
    return {"type": "trees", "trees": [node(t["tree_structure"]) for t in model.booster_.dump_model()["tree_info"]]}


def _folds(families):
    """Whole families, spread over the folds in the order of their names."""
    place = {f: i % FOLDS for i, f in enumerate(sorted(set(families)))}
    return np.array([place[f] for f in families])


def fit(kind, x, y, families, names, seed):
    """Returns the exported model and its chances for each training task, made without having seen its family."""
    if y.min() == y.max():  # nothing to learn; one wrong answer is assumed, so that it is never certain
        chance = (y.sum() + 1) / (len(y) + 2)
        return {"type": "constant", "value": float(np.log(chance / (1 - chance))), "calibration": [1.0, 0.0]}, np.full(len(y), chance)
    raw, fold = np.zeros(len(y)), _folds(families)
    for k in range(FOLDS):
        seen, held = fold != k, fold == k
        if y[seen].min() == y[seen].max():
            raw[held] = np.log((y[seen].sum() + 1) / (len(y[seen]) - y[seen].sum() + 1))
            continue
        raw[held] = _raw(kind, KINDS[kind](seed).fit(x[seen], y[seen]), x[held])
    slope, shift = _calibrate(raw, y)
    chances = np.zeros(len(y))
    for k in range(FOLDS):  # the calibration too must not have seen the family it is judged on
        a, b = _calibrate(raw[fold != k], y[fold != k])
        chances[fold == k] = 1 / (1 + np.exp(-(a * raw[fold == k] + b)))
    return {**_export(kind, KINDS[kind](seed).fit(x, y), names), "calibration": [slope, shift]}, chances


def judge(chances, y):
    """Brier score (lower is better) next to always saying the average, and how far off the chances are in ten groups."""
    groups = np.array_split(np.argsort(chances), 10)
    gap = sum(len(g) * abs(chances[g].mean() - y[g].mean()) for g in groups if len(g)) / len(y)
    return {"brier": round(float(np.mean((chances - y) ** 2)), 4), "brier_of_average": round(float(y.mean() * (1 - y.mean())), 4), "calibration_error": round(float(gap), 4)}


def _choose(chances, models, task):
    """The same rule as Predictor.order, for the held-out chances."""
    likely = [m for m in models if chances[m.id] >= FLOOR]
    best = min(likely, key=lambda m: m.cost(len(task.input) // 4, task.max_tokens)) if likely else models[0]
    return [best] + [m for m in models if m is not best]


async def train(log, data, *, reviews=None, seed=None):
    head = log.header
    if head["dataset"]["sha256"] != data.digest:
        raise Mismatch("this run was made with another version of the dataset")
    seed = head["seed"] if seed is None else seed
    models = [_Model(m) for m in head["models"]]
    reviews = {r["id"]: r["good"] for r in reviews or () if isinstance(r.get("good"), bool)}
    halves, good = split(data.tasks, head["seed"]), {}
    for t in data.tasks:
        row = {m.id: log.cells.get((t.id, m.id)) for m in models}
        if all(c and c["outcome"] == "ok" and _verdict(t, c, reviews) is not None for c in row.values()):
            good[t.id] = {i: {**c, "good": _verdict(t, c, reviews)} for i, c in row.items()}
    learn, test = ([t for t in half if t.id in good] for half in halves)
    if len(learn) < 50 or len({t.family for t in learn}) < FOLDS:
        raise Mismatch(f"only {len(learn)} graded training tasks; at least 50 in {FOLDS} families are needed")

    names = sorted(_row(learn[0]))
    x = np.array([[_row(t)[n] for n in names] for t in learn], dtype=float)
    families = [t.family for t in learn]
    edges = {n: sorted({float(v) for v in np.quantile(x[:, i], np.linspace(0, 1, BINS + 1)[1:-1])}) for i, n in enumerate(names)}
    bins = {n: {"edges": e, "shares": (np.bincount(np.searchsorted(e, x[:, names.index(n)], side="right"), minlength=len(e) + 1) / len(x)).tolist()} for n, e in edges.items()}

    files, chosen = {}, {}
    for kind in KINDS:
        targets, chances = {}, {}
        for m in models:
            y = np.array([good[t.id][m.id]["good"] for t in learn], dtype=float)
            targets[m.id], chances[m.id] = fit(kind, x, y, families, names, seed)
        walks = [_walk(good[t.id], _choose({i: c[n] for i, c in chances.items()}, models, t)) for n, t in enumerate(learn)]
        chosen[kind] = {"quality": round(float(np.mean([w["good"] for w in walks])), 4), "usd_per_1000": round(float(np.mean([w["cost"] for w in walks])) / 1000, 6)}
        files[kind] = {"schema": 1, "features": names, "floor": FLOOR, "targets": targets, "bins": bins,
                       "training": {"source": head["source"], "kind": kind, "dataset": head["dataset"], "tasks": len(learn), "families": len(set(families)), "seed": seed}}
    fine = [k for k in KINDS if chosen[k]["quality"] >= FLOOR] or [max(KINDS, key=lambda k: chosen[k]["quality"])]
    winner = min(fine, key=lambda k: chosen[k]["usd_per_1000"])

    ready = {k: Predictor(f) for k, f in files.items()}  # from here on only what the gateway itself would do
    as_policy = lambda p: lambda t, ms: p.order(features(request_for(t)["messages"], t.max_tokens), ms, len(t.input) // 4, t.max_tokens)[0]
    result = await build(log, data, reviews=[{"id": k, "good": v} for k, v in reviews.items()], extra={k: as_policy(p) for k, p in ready.items()})
    checks, unsure = defaultdict(dict), {}
    for k, p in ready.items():
        rows = [[_row(t)[n] for n in names] for t in test]
        for m in models:
            y = np.array([good[t.id][m.id]["good"] for t in test], dtype=float)
            checks[k][m.id] = judge(np.array([p.chance(m.id, r) for r in rows]), y)
        unsure[k] = round(float(np.mean([not p.order(_row(t), models, len(t.input) // 4, t.max_tokens)[2] for t in test])), 4)
    result["trained"] = {"winner": winner, "floor": FLOOR, "held_out_families_of_training_half": chosen, "test_half": dict(checks), "sent_to_the_strongest_because_unsure": unsure}
    return files[winner], result


def save(path, model):
    with open(path, "w") as f:
        json.dump(model, f)
        f.write("\n")
