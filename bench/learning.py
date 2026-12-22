"""Does the learning route save money without losing quality?    python bench/learning.py

The models are simulated, so the table below decides how often each one is right. The gateway
never sees the table. It only sees votes, and only 3 answers in 10 get one. Two thirds of the
way through, the small model silently gets worse at chat.
"""
import asyncio
import json
import random

from stack import ROOT, stack

N, CHANGE = 6000, 4000
PRICE = {"strong": (1.5, 7.5), "middle": (.3, 2.5), "small": (.1, .4)}
QUALITY = {"chat":    {"strong": .98, "middle": .96, "small": .95},
           "rewrite": {"strong": .98, "middle": .95, "small": .70},
           "code":    {"strong": .96, "middle": .70, "small": .40},
           "maths":   {"strong": .95, "middle": .60, "small": .30}}
ASK = {"chat": "Tell me about your day", "rewrite": "Summarise this mail for me",
       "code": "Write a python function", "maths": "Solve this equation"}


def quality(i, kind, model):
    return .50 if i >= CHANGE and (kind, model) == ("chat", "small") else QUALITY[kind][model]


def summary(rows):
    phases = {"learning (first 1000)": (0, 1000), "settled": (1000, CHANGE),
              "just after the change (500)": (CHANGE, CHANGE + 500), "settled again": (CHANGE + 500, N)}
    return {p: {"good_pct": round(100 * sum(r[1] for r in rows[a:b]) / (b - a), 1),
                "usd_per_1000": round(1000 * sum(r[2] for r in rows[a:b]) / (b - a), 4)}
            for p, (a, b) in phases.items()}


async def main():
    rng = random.Random(7)
    kinds = rng.choices(list(ASK), weights=[45, 25, 20, 10], k=N)
    luck = [rng.random() for _ in range(N)]
    votes = [rng.random() < .3 for _ in range(N)]
    rows, usage = [None] * N, [None] * N
    async with stack() as (c, sim, gw):
        for m in ("alpha", "beta", "gamma"):
            await c.post(f"{sim}/{m}/control", json={"latency_ms": 2})
        h, turn = {"authorization": "Bearer bench"}, iter(range(N))

        async def worker():
            for i in turn:
                r = await c.post(gw + "/v1/chat/completions", headers=h, json={
                    "model": "auto", "max_tokens": 50, "messages": [{"role": "user", "content": ASK[kinds[i]]}]})
                r.raise_for_status()
                d = r.json()
                model = d["model"].split("/")[1]
                good = luck[i] < quality(i, kinds[i], model)
                u = usage[i] = (d["usage"]["prompt_tokens"], d["usage"]["completion_tokens"])
                rows[i] = (model, good, (u[0] * PRICE[model][0] + u[1] * PRICE[model][1]) / 1e6)
                if votes[i]:
                    await c.post(gw + "/v1/feedback", headers=h, json={"id": d["id"], "good": good})
        await asyncio.gather(*[worker() for _ in range(8)])
        learned = (await c.get(gw + "/admin/learned", headers={"authorization": "Bearer admin"})).json()

    def always(model):  # the same requests and the same luck, with one fixed model
        return [(model, luck[i] < quality(i, kinds[i], model),
                 (usage[i][0] * PRICE[model][0] + usage[i][1] * PRICE[model][1]) / 1e6) for i in range(N)]
    out = {"learned": summary(rows), "always strong": summary(always("strong")),
           "always small": summary(always("small"))}
    share = {k: {m: round(sum(1 for i in range(1000, CHANGE) if kinds[i] == k and rows[i][0] == m) /
                          sum(1 for i in range(1000, CHANGE) if kinds[i] == k), 2) for m in PRICE} for k in ASK}
    for k, v in out.items():
        print(k, json.dumps(v))
    print("share when settled", json.dumps(share))
    with open(f"{ROOT}/bench/learning.json", "w") as f:
        json.dump({"requests": N, "vote_share": .3, "results": out, "share_when_settled": share,
                   "scores_at_end": learned}, f, indent=2)

asyncio.run(main())
