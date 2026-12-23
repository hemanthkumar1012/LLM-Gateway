# Routing evaluation

Does a cheaper routing policy still give good answers? This tool asks every model the same tasks once, writes down each answer with its tokens, cost and time, and then works out what four policies would have done with those answers.

| Policy | How it chooses |
|---|---|
| strongest | Always the first model of the list |
| cheapest | Always the lowest price |
| rules | Code and maths go to the strongest, rewriting to the middle one, the rest to the cheapest |
| learned | The gateway's own learner (`gateway/learner.py`), taught by votes on the training half, then frozen |

If a model fails, the next one in the order answers, and both are paid.

## Three kinds of numbers

- **Simulation.** Pretend models whose quality is set in a table. It shows that the method works, and nothing about real models.
- **Live.** Real answers from real providers, with the usage that they report.
- **Replay.** The comparison itself. It reads a recorded run and asks nobody. The report always says which of the two kinds it has read.

`bench/learning.py` is a separate, older simulation with 6,000 requests. Its 60% saving is a simulated number too.

## Without network

```bash
python -m evals check                 # what is in the dataset
python -m evals simulate              # collect and compare with pretend models
```

## With real models (costs money)

Copy `evals/models.example.yaml`, compare each price with the provider's page, and fill in `price_checked`. Then look at the plan:

```bash
export GEMINI_API_KEY=...             # in your own terminal
python -m evals live --models my-models.yaml \
  --allow gemini/gemini-3.8-flash --allow gemini/gemini-3.5-flash-lite \
  --max-usd 0.50 --max-requests 150 --thinking 1000 --out evals/runs/gemini.jsonl
```

`--thinking 1000` leaves room for models that think before they answer; without it their short answers come back empty. This prints the highest possible bill and sends nothing. Add `--send` to start. Stop it with Ctrl+C; the same command goes on where it stopped.

```bash
python -m evals review evals/runs/gemini.jsonl --out reviews.jsonl     # answers a person has to judge
python -m evals report evals/runs/gemini.jsonl --reviews reviews.jsonl
```

## Rules about money

1. The highest possible cost is held before a request leaves, and the run stops before the holds and the bills together cross `--max-usd`.
2. A request is written to disk before it is sent. After a crash it counts as possibly billed and is **never** sent again.
3. Only "rate limited" is tried again, because the provider refused before doing any work.
4. If the provider reports no usage, or the call fails in an unclear way, the cost is *unknown*. It is shown as unknown and the hold stays.
5. If one bill is higher than its hold, a price or a count is wrong, and no new request is sent. Requests that are already on their way finish.

Without a terminal: add the secret `GEMINI_API_KEY` to the repository and start the workflow **real models** by hand. It has the same rules.

These are limits of this tool. Set a spending limit at the provider as well.

## The datasets

| File | Tasks | For |
|---|---|---|
| `datasets/routing-v1.jsonl` | 60 in 20 families, written one by one | Quick checks, small live runs |
| `datasets/routing-v2.jsonl` | 1,000 in 40 families, 200 for each category | Training and real comparisons |

The first line of a file has the version. Each task has `id`, `family`, `category`, `difficulty`, `input`, `reference`, `grading` and `max_tokens`.

- The large file is written by `python -m evals.generate`. References are worked out from the numbers that went into the text. `tests/test_dataset.py` works out 850 of them again from the finished text in another way: programs are run, queries go to SQLite, sums are found by trying. 100 more are checked for the words that must appear.
- Tasks of one family are always on the same side of the split, so a policy never sees a sister of a test task.
- Answers are checked as text, numbers or JSON. Nothing that a model writes is ever run.
- 50 tasks of the large file (6 of the small one) need a person. They are left out of the quality until somebody has judged them.
- Changing a task changes the checksum, and old runs are then refused. Raise the version when you do it.

**No person has reviewed the tasks yet**, so `reviewed_by` is empty in both files. Two ways of working out an answer find wrong references, but not a strange or unclear question. The tasks of a family come from one template, so 1,000 tasks are not 1,000 independent ideas; the ranges therefore count families.

```bash
python -m evals simulate --dataset evals/datasets/routing-v2.jsonl --out evals/runs/sim.jsonl
```

## Training the router

```bash
pip install -r requirements-ml.txt
python -m evals train evals/runs/sim.jsonl --dataset evals/datasets/routing-v2.jsonl --out router.json
python -m evals.repeat        # the whole experiment with seven seeds
```

For each model a classifier learns "will it answer this well?" from things that are known before the call: length, numbers, code, the kind of request and so on (`features` in `gateway/predictor.py`). Logistic regression and LightGBM are compared on families of the training half that were held out; the cheaper one above the floor of 85% wins. The test half is looked at only after that. The scores are turned into real chances with Platt scaling.

| Simulated, mean of 7 seeds | Quality | USD per 1,000 |
|---|---|---|
| strongest | 97.0% | 0.1056 |
| learned (Thompson sampling) | 91.8% | 0.0703 |
| trained | 90.6%, from 81.9% to 96.0% | 0.0478 |

Then set `predictor_file` and `predict_shadow` in `config.yaml`, compare expected and real votes at `GET /admin/predictor`, and only then try `predict_canary: {route: 0.05}`.
