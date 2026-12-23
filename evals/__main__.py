"""python -m evals check | simulate | live | report | review        (see evals/README.md)"""
import argparse
import asyncio
import json
import math
import sys
from datetime import datetime
from pathlib import Path

from . import dataset, live, report, runs
from .collect import collect
from .simulated import MODELS, Simulated

SEED = 7


async def simulation(path, dataset_path=dataset.PATH):
    data = dataset.load(dataset_path)
    log = runs.Log.open(path, runs.header(data, data.tasks, MODELS, "simulation", SEED))
    try:
        await collect(log, data.tasks, MODELS, Simulated(data.tasks, SEED), max_usd=5, max_requests=10_000)
    finally:
        log.close()
    return await report.build(runs.read(path), data)


def money(text):
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be an amount above 0")
    return value


def whole(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def share(text):
    value = float(text)
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return value


def options():
    p = argparse.ArgumentParser(prog="python -m evals")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="read the dataset and say what is in it")
    c.add_argument("--dataset", default=dataset.PATH)
    s = sub.add_parser("simulate", help="run everything with pretend models, without network")
    s.add_argument("--dataset", default=dataset.PATH)
    s.add_argument("--out")
    s.add_argument("--publish", action="store_true", help="replace the published simulation")
    v = sub.add_parser("live", help="ask real models; shows the plan unless --send is given")
    v.add_argument("--dataset", default=dataset.PATH)
    v.add_argument("--models", required=True, help="YAML file with models and prices, strongest first")
    v.add_argument("--allow", action="append", default=[], metavar="NAME/MODEL")
    v.add_argument("--max-usd", type=money, required=True)
    v.add_argument("--max-requests", type=whole, required=True)
    v.add_argument("--out", required=True, help="the record of the run; the same file continues it")
    v.add_argument("--tasks", type=whole, help="only the first N tasks")
    v.add_argument("--concurrency", type=whole, default=4)
    v.add_argument("--timeout", type=money, default=60)
    v.add_argument("--retries", type=int, choices=range(4), default=1, help="only after 'rate limited', which is not billed")
    v.add_argument("--thinking", type=int, choices=range(0, 8001), metavar="0..8000", default=0,
                   help="more tokens for each answer, for models that think first; they are paid like the answer")
    v.add_argument("--seed", type=int, default=SEED)
    v.add_argument("--send", action="store_true", help="really send the requests and spend money")
    r = sub.add_parser("report", help="compare the policies on a recorded run")
    r.add_argument("run")
    r.add_argument("--dataset", default=dataset.PATH)
    r.add_argument("--reviews")
    r.add_argument("--vote-share", type=share, default=1.0)
    r.add_argument("--json", action="store_true")
    w = sub.add_parser("review", help="write the answers that a person has to judge")
    w.add_argument("run")
    w.add_argument("--dataset", default=dataset.PATH)
    w.add_argument("--out", required=True)
    t = sub.add_parser("train", help="train a router on a recorded run (needs requirements-ml.txt)")
    t.add_argument("run")
    t.add_argument("--dataset", default=dataset.PATH)
    t.add_argument("--reviews")
    t.add_argument("--out", required=True, help="the file for predictor_file in the gateway's settings")
    t.add_argument("--publish", action="store_true", help="replace the published comparison")
    return p


def main(argv=None) -> int:
    a = options().parse_args(argv)
    try:
        return COMMANDS[a.command](a)
    except (dataset.Invalid, live.Refused, runs.Mismatch, FileNotFoundError) as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2


def check(a):
    data = dataset.load(a.dataset)
    print(f"{data.about['name']} {data.about['version']}: {len(data.tasks)} tasks in {len({t.family for t in data.tasks})} families")
    for c in dataset.CATEGORIES:
        mine = [t for t in data.tasks if t.category == c]
        print(f"  {c:<14}{len(mine):>4}, {sum(t.method == 'human' for t in mine)} for a person to judge")
    return 0


def simulate(a):
    path = Path(a.out or runs.RUNS / f"simulation-{datetime.now():%Y%m%d-%H%M%S}.jsonl")
    result = asyncio.run(simulation(path, a.dataset))
    print(report.text(result), f"\n\nRecorded in {path}")
    if a.publish:
        target = runs.baseline(result["dataset"]["version"])
        target.write_text(json.dumps(result, indent=2) + "\n")
        print(f"Published in {target}")
    return 0


def ask_live(a):
    data = dataset.load(a.dataset)
    tasks = data.tasks[:a.tasks]
    models = live.load_models(a.models, a.allow)
    print(f"{len(tasks)} tasks for {', '.join(m.id for m in models)}: {len(tasks) * len(models)} requests, "
          f"at most ${live.plan(tasks, models, a.thinking) / 1e6:.4f}. The run stops before ${a.max_usd:g} or {a.max_requests} requests.")
    if not a.send:
        print("Nothing was sent. Add --send to spend money.")
        return 0
    try:
        result = asyncio.run(live.run(a.out, data, tasks, models, seed=a.seed, max_usd=a.max_usd, max_requests=a.max_requests,
                                      concurrency=a.concurrency, timeout_s=a.timeout, retries=a.retries, thinking=a.thinking))
    except KeyboardInterrupt:
        print("Stopped. The same command goes on from here.")
        return 130
    print(f"Sent {result['sent']} requests. Spent or on hold: ${result['committed_usd']:.4f}. "
          f"{'Stopped early: ' + result['stopped'] if result['stopped'] else 'All tasks were asked.'}")
    return 0


def show_report(a):
    reviews = [json.loads(x) for x in Path(a.reviews).read_text().splitlines()] if a.reviews else None
    result = asyncio.run(report.build(runs.read(a.run), dataset.load(a.dataset), reviews=reviews, vote_share=a.vote_share))
    print(json.dumps(result, indent=2) if a.json else report.text(result))
    return 0


def review(a):
    rows = report.to_review(runs.read(a.run), dataset.load(a.dataset))
    Path(a.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(f"{len(rows)} answers in {a.out}. Set good to true or false, then use report --reviews {a.out}")
    return 0


def train_router(a):
    from . import train
    reviews = [json.loads(x) for x in Path(a.reviews).read_text().splitlines()] if a.reviews else None
    model, result = asyncio.run(train.train(runs.read(a.run), dataset.load(a.dataset), reviews=reviews))
    train.save(a.out, model)
    print(report.text(result), "\n\n" + json.dumps(result["trained"], indent=2), f"\n\nSaved {result['trained']['winner']} in {a.out}")
    if a.publish:
        target = runs.HERE / "baselines" / f"trained-v{result['dataset']['version'].split('.')[0]}.json"
        target.write_text(json.dumps(result, indent=2) + "\n")
    return 0


COMMANDS = {"check": check, "simulate": simulate, "live": ask_live, "report": show_report, "review": review, "train": train_router}

if __name__ == "__main__":
    sys.exit(main())
