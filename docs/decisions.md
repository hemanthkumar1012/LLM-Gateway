# Design decisions

Each one names what was chosen, what was left out, and the price that is paid for it.

## Hold the money before the call
- Chosen: One atomic Redis script checks the limit and the budget and holds the highest possible cost. The real cost replaces it afterwards.
- Left out: Check the balance first and add the cost later. 200 requests at the same moment would all see enough money.
- Price: Near the end of a budget, requests are refused although a little money is left.
- Proof: spec/Budget.tla

## Charge a hold that nobody closes
- Chosen: When a gateway dies in the middle of a request, its hold is charged in full.
- Left out: Give the hold back. That was the first version. The model checker found an order of events in which the provider's bill crosses the budget.
- Price: A crash costs the team the highest possible price of the requests that were on the way, not their real price.
- Proof: spec/BudgetOld.cfg

## Redis for shared state, not a consensus system
- Chosen: One Redis with its log on disk. All rules run inside it as scripts, so gateway copies need no locks and hold nothing themselves.
- Left out: Raft or a database with transactions on each request. Safer against losing a disk, but several times slower on every call.
- Price: Redis is a single point. While it is away, requests are refused, because spending cannot be checked.
- Proof: bench/chaos.py

## Refuse when Redis is away
- Chosen: No answer is better than an unlimited bill. One setting changes this for teams that prefer to stay available.
- Left out: Let requests pass and count later. A long outage would then have no spending limit at all.
- Price: A restart of Redis is felt by users as a short wait, if their client tries again, or as an error, if it does not.
- Proof: tests/test_gateway.py

## One circuit breaker for all copies
- Chosen: Results of all gateways go into one breaker for each line. After a failure, a single request tests the line.
- Left out: A breaker inside each copy. Twenty copies would each have to fail five times before all of them stop.
- Price: One more small trip to Redis for each call.
- Proof: spec/Breaker.tla

## Hedge a few requests, not all
- Chosen: A request that takes longer than usual also asks the next line. At most 10% of requests may do this.
- Left out: Ask two providers every time. It is the fastest design and doubles the bill, and in an outage it doubles the load on the provider that is left.
- Price: During a long slow phase the allowance runs out, and some users wait until the breaker opens.
- Proof: gateway/router.py

## Predict designs from the log
- Chosen: The design studio draws from recorded calls and plays the gateway's own rules on them.
- Left out: Formulas that treat failures as independent. They promise too much, because outages hit many requests in the same minute.
- Price: It knows nothing about a line that was never asked, so backups have to be measured with small test calls.
- Proof: bench/design.py

## A model may advise, only code may act
- Chosen: The AI engineer picks from causes that measured facts support and from a fixed list of changes. A person approves, and real requests check the result.
- Left out: An agent with free access to the configuration.
- Price: It cannot repair anything that is not on the list.
- Proof: workspaces/engineer.py

## Workspaces share tables, not data
- Chosen: One database schema. Every query carries the workspace id, and keys are encrypted for their workspace alone.
- Left out: A database for each customer. Stronger walls, but thousands of databases to migrate and watch.
- Price: One forgotten condition would leak data. Tests try to read, change and delete another workspace's data.
- Proof: tests/test_workspaces.py

## aiohttp and Python, not a rewrite in Go or Rust
- Chosen: Measure first. A lighter HTTP client and grouped Redis scripts made one core four times faster.
- Left out: A rewrite. The provider takes a second or more, the gateway takes about a millisecond of processor time.
- Price: More machines at very high traffic. The capacity calculator shows how many.
- Proof: bench/speed.py

## Tell the caller when nobody can know
- Chosen: A repeated request with the same key gets the first answer. If the first one broke off, the caller hears "unknown".
- Left out: A promise of exactly one provider call. A provider can answer and bill while the connection breaks.
- Price: After a crash the caller must decide whether to ask again with a new key.
- Proof: tests/test_reliability.py

## Retries with an allowance
- Chosen: Requests earn retries, at most one for every ten requests, plus a reserve for short outages.
- Left out: A fixed number of retries for each request. In a long outage that multiplies the traffic just when it hurts most.
- Price: In a long outage most requests fail without a second round.
- Proof: bench/storm.py

## The trained router starts in the shadow
- Chosen: It writes down its choices next to real traffic first, then gets a small share, and is taken off by a statistical test.
- Left out: Switching it on after a good test result. In one of seven repetitions it missed its quality floor.
- Price: It saves nothing until somebody has looked at the shadow numbers.
- Proof: evals/repeat.py

## No cache for similar questions
- Chosen: Only exact repeats are answered from the cache.
- Left out: A semantic cache. Questions that differ in one number look the same to it and have other answers.
- Price: The same question in other words is paid for again.
- Proof: bench/semantic_cache.py
