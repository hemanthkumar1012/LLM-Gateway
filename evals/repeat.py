"""Is the trained router good, or was one split lucky? python -m evals.repeat     (about 5 minutes)

The whole experiment with simulated answers, seven times: another split, other luck, a new training."""
import asyncio
import json
import statistics
import tempfile
from functools import partial
from pathlib import Path

from . import dataset, generate, report, runs, train
from .collect import collect
from .simulated import MODELS, Simulated

OUT = runs.HERE / "baselines" / "trained-v2-seeds.json"


async def main(seeds=range(1, 8)):
    data, rows = dataset.load(generate.PATH), []
    train.build = partial(report.build, repeats=30)
    with tempfile.TemporaryDirectory() as d:
        for seed in seeds:
            path = Path(d) / f"{seed}.jsonl"
            log = runs.Log.open(path, runs.header(data, data.tasks, MODELS, "simulation", seed))
            try:
                await collect(log, data.tasks, MODELS, Simulated(data.tasks, seed), max_usd=5, max_requests=10_000)
            finally:
                log.close()
            _, r = await train.train(runs.read(path), data)
            winner = r["trained"]["winner"]
            show = lambda p: {"quality": p["quality"], "usd_per_1000": p["usd_per_1000"]}
            rows.append({"seed": seed, "winner": winner, "trained": show(r["policies"][winner]), "learned": show(r["policies"]["learned"]),
                         "strongest": show(r["policies"]["strongest"])})
            print(json.dumps(rows[-1]), flush=True)
    mean = {name: {k: round(statistics.mean(x[name][k] for x in rows), 4) for k in ("quality", "usd_per_1000")} for name in ("trained", "learned", "strongest")}
    out = {"source": "simulation", "dataset": data.about["version"], "floor": train.FLOOR, "seeds": rows, "mean": mean,
           "below_floor": sum(x["trained"]["quality"] < train.FLOOR for x in rows)}
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"mean": mean, "below_floor": out["below_floor"]}))

if __name__ == "__main__":
    asyncio.run(main())
