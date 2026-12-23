# Upgrade progress

| Phase | State |
|---|---|
| 1. Validate routing with actual usage | Tool and 1,000 tasks done and tested. **The real-provider run and the review by a person are pending**, so it is not verified against real models |
| 2. Reliability under partial failure | Done and tested, on local processes and simulated providers |
| 3. Train a routing model | Done and tested on **simulated** answers. Shadow and canary work; nothing is switched on |
| 4. Serving and observability | Adapter, metrics, spans, dashboard and benchmark done, tested with a stand-in. **A run with a real vLLM server is pending**, because it needs a GPU |

Everything below was measured on one 2-core machine with Python 3.13 on 23 December 2026.

## Phase 1

| Check | Result |
|---|---|
| Tasks | 1,000 in 40 families (`datasets/routing-v2.jsonl`), next to the first 60 |
| References worked out a second way | 850 of 950 checked tasks. A wrong reference planted in each of the 34 families was found every time |
| `reviewed_by` | Empty. 120 tasks were read by the assistant that wrote the generator, which does not count as a review |
| Simulation, seed 7, 500 test tasks | strongest 96.8%, learned 92.0% (34% cheaper), rules 80.8%, cheapest 65.0% |

Pending, needs a key and a budget (or the workflow "real models" on GitHub, started by hand):

```bash
python -m evals live --models my-models.yaml --allow gemini/gemini-3.8-flash --allow gemini/gemini-3.5-flash-lite \
  --max-usd 0.50 --max-requests 150 --thinking 1000 --out evals/runs/gemini.jsonl --send
```

## Phase 2

| Wanted | Before | Now |
|---|---|---|
| One deadline, per-provider limits, breaker | Existing | Reused. A caller can shorten the deadline |
| Shared attempt budget, jitter, provider hints | Missing (one call for each provider) | `retry_rounds`, `max_attempts`, allowance `retry_ratio` |
| Failover only before the first word, clear error after it | Existing | Unchanged, checked again with retries on |
| Stop the call when the caller leaves | Streams only | Also before the answer, with `cancel_on_disconnect` |
| Idempotency | Missing | `gateway/idempotency.py` |
| Failed calls that may be billed | Not counted | `billing` for each attempt, `unconfirmed_usd`, a metric |

| Check | Result |
|---|---|
| New tests | 34, of which 22 fail on the code before. The other 12 describe behaviour that must stay |
| Mistake found by them | The retry allowance was read before the pause and taken after it, so 200 waiting requests all saw it free |
| Chaos test with the options off | Same numbers as published: 100% answered, 98.31% on the first try, all three money promises kept |
| Short outage (0.6 s) | 4.2% answered without retries, 100% with them |
| Long outage (8 s), calls for each request | 2.0 without retries, 2.4 with the allowance, 5.6 without a limit |
| 100 requests sent twice | 200 provider calls without a key, 100 with one |
| Processor time for each request, median of 3 | 0.80 ms before, 0.82 ms after |

## Phase 3

| Check | Result |
|---|---|
| Mean of 7 seeds, simulated | trained 90.6% at $0.048, learned 91.8% at $0.070, strongest 97.0% at $0.106 for 1,000 requests |
| Worst seed | 81.9%, below the floor of 85% |
| Calibration error on unseen families, seed 7 | 2.7 points for the strong model, 9.0 for the middle one, 9.7 for the small one |
| Exported file against the libraries | Same scores for 400 random rows, for both kinds |
| Shadow | 20 requests, 20 provider calls, no answer changed |
| Canary with a broken choice, or poor votes | Taken off by itself; every request was still answered |

Contextual bandits: not needed yet. The share of the canary is drawn at random and known, which such a comparison would need.

## Phase 4

| Check | Result |
|---|---|
| Time added by the gateway to the first token | 3.1 ms from outside, 2.0 ms by its own metric |
| Batching and prefix cache | Seen by the benchmark with the stand-in. Its speeds are invented, so its numbers say nothing about vLLM |
| Quantization, GPU memory | Not measured: no GPU |
| Spans | No prompt, answer or provider error text, checked by a test |
| Labels | Names that users choose do not become labels, checked by a test |
| Queue-aware routing | Built (`max_waiting`) |
| Cache for similar questions | Studied and rejected: 76% wrong hits at 95% similarity on these tasks |
| Cost forecasting, adaptive timeouts, several regions | Not studied |

Pending, needs a GPU: `python bench/serving.py --url http://localhost:8000/v1 --model NAME --name bf16`, then the same with other server settings.

## Changed behaviour with default settings

- Attempts in answers have one more field, `billing`. Answers and errors may have `unconfirmed_usd`.
- `Idempotency-Key` used to be ignored and now works. `x-gateway-timeout-ms` is new.
- When all providers ask to wait, `retry-after` is at least their shortest hint.

## Rollback

Every new option is off without a line in `config.yaml`; remove the line to go back. There is no migration. Records in Redis (`idem:`, `predict:`, `predicted:`) expire by themselves, and older gateways ignore them.
