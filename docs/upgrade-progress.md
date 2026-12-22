# Upgrade progress

Baseline: commit `e6937ab`, Python 3.13.18, one 2-core machine. State: released on 23 December 2026.

| Phase | State |
|---|---|
| 1. Validate routing with actual usage | Tool done, tested and released. **The real-provider run is pending**, so the phase is not verified against real models |
| 2. Reliability under partial failure | Not started |
| 3. Train a routing model | Not started |
| 4. Serving and observability | Not started |

## Phase 1: what was already there

| Wanted | Before | Now |
|---|---|---|
| Provider adapters | Existing, `gateway/providers.py` | Reused without a change |
| Learned routing | Existing, `gateway/learner.py` | Reused without a change |
| 6,000-request simulation | Existing, `bench/learning.py` | Unchanged; called a simulation wherever it is shown |
| Evaluation with graded tasks | Missing | `evals/` |
| Budget for an evaluation | Partial: the gateway has budgets for teams, the benchmarks had none | `evals/collect.py`, `evals/runs.py` |
| Rule-based policy | Missing | `evals/policies.py` |
| 1,000 reviewed tasks | Missing | 60 tasks, not reviewed yet |

## Evidence

| Check | Result |
|---|---|
| Whole suite before | 131 passed |
| Whole suite after | 168 passed (37 new) |
| Workspace suites on Postgres | 43 passed |
| `bench/learning.py` on the untouched commit | $0.0437 per 1,000 requests when settled, published $0.0439; good answers 94.1%, published 94.5% |
| Removing the hold before sending | Caught by the tests, after the first version of the test had missed it |
| Asking lost requests again, or calling failures free | Caught |
| Command line over HTTP, against a local gateway | 60 requests with one interruption: 60 sent in total, none twice, 1 marked as possibly billed |

Simulated comparison, dataset 1.0.0, seed 7, 30 test tasks of which 24 are graded (`evals/baselines/simulation-v1.json`). **These are not measurements of real models.**

| Policy | Quality | 95% range | USD per 1,000 | USD per correct answer |
|---|---|---|---|---|
| strongest | 100% | 63.1 to 100% | 0.1056 | 0.0000987 |
| cheapest | 58.3% | 37.5 to 79.2% | 0.0070 | 0.0000113 |
| rules | 75.0% | 50.0 to 95.8% | 0.0283 | 0.0000443 |
| learned | 85.4% | 76.2 to 93.3% | 0.0605 | 0.0000692 |

With only 30 tasks to learn from, the learned policy costs 43% less than the strongest model and gives fewer good answers.

## Changed behaviour

None in the gateway. The website keeps its design; the Results page has one new section, which reads `evals/baselines/simulation-v1.json`.

## Rollout and rollback

The evaluation is a separate command. The gateway does not import it, there is no migration and no new dependency. To go back, remove the new section of `web/src/pages/Results.jsx`, the `COPY evals/baselines` line in both Dockerfiles, `evals/` and `tests/test_evals.py`.

## Limits

- The dataset is small, made up, and not reviewed by a person.
- Live runs call the provider adapters directly. They measure models and policies, not the time that the gateway adds.
- The learner is taught by perfect votes on every training task. Use `--vote-share 0.3` for something closer to real use.
- A price table with steps, such as a higher price for long prompts, is not modelled.

## Pending, needs a key and a budget

```bash
python -m evals live --models my-models.yaml --allow gemini/gemini-3.8-flash --allow gemini/gemini-3.5-flash-lite \
  --max-usd 0.50 --max-requests 150 --out evals/runs/gemini.jsonl --send
```

## Next

Have a person check the 60 tasks, then do the run above. After that, Phase 2.
