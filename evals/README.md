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
  --max-usd 0.50 --max-requests 150 --out evals/runs/gemini.jsonl
```

This prints the highest possible bill and sends nothing. Add `--send` to start. Stop it with Ctrl+C; the same command goes on where it stopped.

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

These are limits of this tool. Set a spending limit at the provider as well.

## The dataset

`datasets/routing-v1.jsonl`: 60 made-up tasks in 20 families (coding, maths, extraction, summarisation, support). The first line has the version. Each task has `id`, `family`, `category`, `difficulty`, `input`, `reference`, `grading` and `max_tokens`.

- Tasks of one family are always on the same side of the split, so the learner never sees a sister of a test task.
- Answers are checked as text, numbers or JSON. Nothing that a model writes is ever run.
- Six tasks need a person. They are left out of the quality until somebody has judged them.
- Changing a task changes the checksum, and old runs are then refused. Raise the version when you do it.

**It is small.** Eight graded families in the test half give ranges of 30 points and more. That is enough to test the tool, not to choose a model. Nobody but the author's assistant has checked the tasks yet, so `reviewed_by` is empty. The goal is 1,000 reviewed tasks.
