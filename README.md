# LLM Gateway with smart fallbacks

[![tests](https://github.com/hemanthkumar1012/LLM-Gateway/actions/workflows/test.yml/badge.svg)](https://github.com/hemanthkumar1012/LLM-Gateway/actions/workflows/test.yml)

**[Live demo](https://llm-gateway-lac.vercel.app)** (simulated providers; the free server may need a minute to wake up)

One address for every LLM call. It gives each team a budget and a rate limit, moves requests to a backup when a provider fails or is slow, hides personal data, answers repeated questions from a cache, learns which cheaper model is good enough, and protects live users when providers are full. It speaks the OpenAI chat format, so existing OpenAI client code works by changing the base URL.

![Your app calls the gateway, which tries three models in order. Redis keeps limits and budgets; Prometheus, Grafana, OpenTelemetry and Jaeger record what happens](docs/how-it-works.png)

![The start page: every train is a request. The first line is cut, so it goes to the second model](docs/demo.png)

## Failure drills

The [live map](https://llm-gateway-lac.vercel.app/live#drills) has five drills. Each one says what must happen, breaks the simulated providers behind the running gateway, sends real requests, and then shows expected against measured. Before a drill starts it waits until every line is open again, because a provider that is still switched off would make the drill pass without testing anything.

The result is drawn as a train graph, the diagram that railways plan with. The rules and the judging are in `web/src/drills.js` and are tested with `npm test`.

## The console

The website asks everybody to sign in first; recruiters can look around with one click. An account gives you a [workspace](https://llm-gateway-lac.vercel.app/console) to run a gateway of their own.

![A workspace under traffic: the first line has failed and is closed](docs/console.png)

- **Providers.** Connect Gemini, OpenAI, Anthropic, Groq, OpenRouter or DeepSeek with your own key, or use three simulated ones that you can break on purpose.
- **Routes.** Drag the lines into the order they are tried, set prices, and see who answers and what it costs when each line fails.
- **Keys.** Each app gets its own key with a rate limit, a monthly budget, an end date and personal data masking.
- **Requests.** Every request has a timeline of which provider was asked, when, and how it ended.
- **Playground.** Send one message to two routes and compare the answer, time and cost. Ask for JSON that fits a schema, or play the tool yourself.
- **Design studio.** Every order of your providers, with and without racing, played on the calls from your own log. Say how many requests must be good and how long the slowest may wait, imagine a provider being down, and use the cheapest design that fits.
- **Reliability.** Set a target such as 99% within 3 seconds. See how much error budget is left, how fast it is used and which line used it. Trials are refused when it is gone.
- **AI engineer.** When a line closes, it reads the log, tests every line, names the cause and suggests one change. You approve. It checks the result, and takes the change back if it did not help.
- **Replays.** Ask a new model the questions of the past, and compare the answers side by side before any user sees them.
- **Account.** A photo, a name, contact details and links that only the members of your workspaces can see.
- **Team, alerts and activity.** Owners, editors and viewers, invitation links, messages to Slack, Discord or Google Chat, a log of who changed what, and the request log as CSV.
- **Trials.** Give a new model a small share of the traffic. It is taken off by itself if it is clearly worse.

![The AI engineer has found the cause and waits for a decision](docs/engineer.png)

How it is kept safe:

- Provider keys are encrypted with AES-GCM and bound to their workspace, so a stored key copied into another workspace cannot be opened. The browser never gets one back.
- Gateway keys are shown once. Only a fingerprint is stored.
- Users pick a service from a fixed list and cannot type an address, so the server cannot be used to reach private networks.
- Every query carries the workspace id. Limits, budgets, breakers and the cache are separate too, so one customer's broken provider never closes a line for another.
- The text of requests is not stored unless the owner switches it on.

## Architecture

The [architecture page](https://llm-gateway-lac.vercel.app/architecture) plays six stories on a plan of the system: a normal request, a silent provider, a dead server, a lost Redis, a new model and the AI engineer. The reasons are in [docs/decisions.md](docs/decisions.md): what was chosen, what was left out, and the price.

![The architecture page: a server has died and the client's second try is answered by another one](docs/architecture.png)

**Chaos test.** Three gateways take 60 requests a second while five things break. The client tries again up to two times, as the OpenAI library does. (`python bench/chaos.py`)

| What was broken | Answered | On the first try |
|---|---|---|
| One gateway is killed | 100.0% | 94.44% |
| The main provider hangs | 100.0% | 100.0% |
| Redis freezes for 2 seconds | 100.0% | 100.0% |
| Redis is killed and restarted | 100.0% | 28.36% |
| Every gateway is replaced, one by one | 100.0% | 100.0% |
| **All 84 seconds** | **100.0%** | 98.31% |

A second team's budget of $0.2000 ran out while things were breaking. The provider simulator keeps its own books: it billed $0.1958, and the gateway had counted $0.1986. The count is higher because the requests of the killed gateway were charged at their highest possible price.

**Checked models.** `spec/` describes the rules for budgets and for the shared circuit breaker in TLA+. A program tries every order of events (247,179 situations for the budget, on each push). It found a hole that no test had found: an expired hold was given back, although the provider could still bill it. Now it is charged.

**Kubernetes.** `kubectl apply -k deploy/demo` starts three gateways that scale by themselves, Redis with its data on disk, and the simulator. On each push GitHub Actions replaces every gateway in a small cluster during a steady load, and one lost request fails the check.

## The LangGraph agent

`agent/` holds a customer support agent built with [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview).

It works in six steps: read, look up, write, check, approve and send. If the check or the manager says no, it writes the reply again.

- **The model only reads and writes.** An order number counts only if the customer wrote it and the order exists. The refund comes from a rule in code. Every amount and policy name in the reply is checked against the facts.
- **A person approves money.** The graph pauses with `interrupt`, its state is saved, and it continues after the decision. If the manager refuses, the agent rewrites the reply without the refund.
- **It remembers the conversation**, so "When do I get the money?" works without repeating the order number. Memory is kept in the server process and is lost on a restart; a database checkpointer would keep it.
- **Policy search is BM25** in about 15 lines. Four short pages do not need embeddings or a vector database.
- **It has no code for provider failures.** Every call goes through the gateway. The demo can stop a provider after the first step, and the agent still finishes.

The gateway itself does not use LangChain. It needs exact control over timeouts, cancelling and streaming, so it calls the providers directly.

## Measured results

Providers are simulated (80 ms each) and everything ran on one 2-core machine. Raw numbers are in `bench/*.json`; run it yourself with `python bench/run.py`.

**Outage.** 50 requests a second. The main provider hangs for 10 seconds. Figures are for those 10 seconds.

| | Answered | Slower than 1 s | 99th percentile |
|---|---|---|---|
| One provider, no backup | 0.2% | – | – |
| Backup only | 100% | 99.8% | 2094 ms |
| Backup + circuit breaker and call limits | 100% | 5.4% | 2088 ms |
| **All of these + hedging** | **100%** | **0%** | **210 ms** |

**Slow tail.** The provider is healthy, but 1 answer in 25 takes 1.5 s longer. Hedging cuts the 99th percentile from 1585 ms to 211 ms and makes 4% more provider calls.

**Cache.** 200 identical requests at the same moment make 1 provider call, not 200.

**Learning router.** 6000 requests of four kinds go to three simulated models. The gateway sees only votes, and only on 30% of answers. After the first 1000 requests:

| | Good answers | Cost per 1000 requests |
|---|---|---|
| Always the strongest model | 97.0% | $0.111 |
| Always the cheapest model | 70.1% | $0.006 |
| **Learned** | **94.5%** | **$0.044 (60% less)** |

Then the cheapest model silently gets worse at chat. Quality drops to 83% over the next 500 requests, and is back at 94.5% after that. (`python bench/learning.py`)

These savings come from a simulation in which a table decides how often each model is right. They are not evidence about real providers. To measure real ones, with a hard budget, use the [routing evaluation](evals/README.md): `python -m evals simulate` works without network, `python -m evals live` asks real models. **No real run has been done yet.**

**Predictions of the design studio.** From the log of one route it predicted six other designs, and then each was really run with 3000 requests. In two runs of this test, the share of answered requests was off by at most 1.4 points, cost by 7%, and the slowest 5% by 15%. (`python bench/design.py`)

**Retries.** Two providers fail together, 40 requests a second. (`python bench/storm.py`)

| | Answered during a 0.6 s outage | Provider calls for each request, in an 8 s outage |
|---|---|---|
| No retries (default) | 4.2% | 2.0 |
| **Retries with an allowance** | **100.0%** | **2.41** |
| Retries without a limit | 100.0% | 5.63 |

Retries save a short outage. Without a limit they make a long one worse, because a provider that is trying to come back gets almost three times the traffic.

**Trained router.** 1,000 tasks, half of the task families for training and the other half for the test, repeated with seven seeds. The answers are simulated. (`python -m evals.repeat`)

| | Good answers | Cost per 1000 requests |
|---|---|---|
| Strongest model | 97.0% | $0.106 |
| Learning router | 91.8% | $0.070 |
| Trained router | 90.6% | $0.048 |

It is cheaper on average, but in 1 of the 7 runs it fell to 81.9%, below the promised 85%, because it met kinds of tasks that it had never seen. That is why it is off by default and starts in shadow mode.

**A cache for similar questions was tried and not built.** On the 950 checked tasks, a cache that accepts texts with 95% the same letter groups would have given a wrong answer in 76% of its hits: "Rs 400" and "Rs 900" look alike. These tasks come from templates, so this is close to the worst case. (`python bench/semantic_cache.py`)

**Trials of a new model.** Two equally good models, compared after every request, 400 times over. (`python bench/releases.py`)

| New model | Usual test (z-test at 5%) | This gateway |
|---|---|---|
| Just as good: thrown out by mistake | 27.8% of the time | **0%** |
| Fails 50% instead of 2%: caught after | 10 requests | 15 requests |
| Fails 10% instead of 2%: caught after | 16 requests | 222 requests |
| Fails 5% instead of 2%: caught after | 58 requests | 1092 requests (92% caught within 2000) |

The price of no false alarms is patience with small differences.

**Overload.** One provider that can do 100 calls a second is asked for 150: 50 from live users and 100 from background jobs. (`python bench/overload.py`)

| | Live users answered | Batch answered | Answers per second |
|---|---|---|---|
| No protection | 0% | 0% | 0 |
| Circuit breaker only | 30.2% | 30.2% | 45 |
| **Breaker + overload control** | **100%** | **50.7%** | **101** |

Without protection nobody gets an answer, although the provider is busy the whole time: every reply arrives after its caller has given up.

**Speed.** One gateway needs 0.96 ms of processor time for a request, about 1040 requests a second on one core. Before the rewrite of the hot path it was 3.86 ms and 260. (`python bench/speed.py`) The gateway adds about 3.8 ms to a request (median).

## Run it

```bash
cp .env.example .env          # add GEMINI_API_KEY for real answers
docker compose up --build
```

| Page | Address |
|---|---|
| Website (map, console, agent, monitoring) | http://localhost:8000 |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| Traces (Jaeger) | http://localhost:16686 |

Without Docker: start Redis, run `pip install -r requirements.txt -r requirements-agent.txt`, then `./run_local.sh`. To work on the website, keep that running and use `cd web && npm run dev`.

Without any API key the `demo` route works with simulated providers. With `GEMINI_API_KEY` set, a `smart` route appears.

```python
from openai import OpenAI
client = OpenAI(base_url="http://localhost:8000/v1", api_key="demo-search")
client.chat.completions.create(model="smart", messages=[{"role": "user", "content": "Hello"}])
```

**Demo:** open the website, set the first model to "No answer" and send a request. The second one answers instead. Send 30 at once: the breaker opens and its line closes. "With personal data" shows what is hidden from the provider.

**Hosting the demo.** `Dockerfile.demo` puts Redis, the simulator and the gateway in one container, which is enough for a free Render service. `vercel.json` builds the website on Vercel and forwards its calls to Render.

**Sign in with Google.** Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `PUBLIC_URL`, and the console shows "Continue with Google" for signing in and accepting an invitation. It uses the authorization code flow with PKCE, a state that works once and only in the browser that started, and a nonce. The e-mail address and Google's account number are read. The name and the photo are copied once to fill in the account page. No Google token is stored. A password account is never joined to Google by its address alone, because password accounts do not prove that the address is theirs: whoever registered it first could otherwise share the account. Its owner signs in with the password once and presses "Connect Google".

**Keeping workspaces.** Set `WORKSPACES=true` to turn on the console. Data goes to Postgres if `DATABASE_URL` is set (tables live in their own schema, `llm_gateway`), otherwise to a local SQLite file. Set `MASTER_KEY` to a long random text and keep it outside the database: it encrypts the provider keys, and saved keys cannot be opened without it.

**Real Gemini on the public demo.** Set `GEMINI_API_KEY` in the hosting dashboard. Only the `visitor` team in `config.demo.yaml` can reach it. All visitors share 10 requests a minute and a small monthly budget, answers are capped in length, and personal data is masked.

## How it works, and why

**Budgets use hold and settle.** Checking "is there money left?" and adding the cost afterwards fails when 200 requests arrive together, because all of them see the same balance. Here each request first holds its estimated worst-case cost in one atomic Redis step. After the answer, the hold is replaced by the real cost. If a gateway crashes, its holds expire and are charged in full, because the provider may already have done the work.

**Two token buckets per team.** One counts requests and one counts tokens. A single Lua script checks both, so either both are charged or neither is. It uses the Redis clock, so gateway copies with different clocks agree.

**The circuit breaker is shared.** When one gateway finds that a provider is down, every copy stops calling it. After 5 seconds exactly one request tests it. The first version doubled the wait after each failed test. The load test showed this only delayed recovery, so the wait is now constant.

The breaker judges the last 20 calls, not the last 10 seconds. In a time window, hundreds of old successes can hide a provider that has just died.

**Hedging.** If the first provider takes longer than 1.5 × its usual 90th percentile, the next one is asked too, and the first answer wins. Three details matter:
- *Hedging can blind the breaker.* The slow call is cancelled before it can time out, so a dead provider would never be counted as failing. An overtaken call is therefore reported as a failure.
- *A recovery probe is never cancelled*, even if it loses. Otherwise a provider that came back a little slower would stay blocked for ever.
- *Hedges cost money.* The budget holds enough for two calls, the loser's prompt is charged, and hedges are capped at 10% of requests over time, with a burst of 50.

**Personal data.** Emails, phone numbers, PAN, Aadhaar and card numbers become markers such as `[EMAIL_1]` before the prompt leaves, and are put back in the answer. Aadhaar and card numbers are checked by their checksum, so an order number is left alone. In a stream a marker can arrive in pieces, so an unfinished one is held back. Turn it on per team with `mask_personal_data`.

**Cache.** Only exact repeats match, separately for each team. When identical requests arrive together, one does the work and the rest wait, even across gateway copies. If that one fails, the others go on their own instead of failing one after another. The cache holds masked text, so two people asking the same question about different email addresses share one answer, and each sees their own address.

**Tool calls across providers.** The request uses the OpenAI format, and the gateway translates it for Gemini and Anthropic, streaming included. A conversation can start on one provider and continue on another in the middle of a tool call.
- *Gemini 3 signs its tool calls* and refuses the next step without the signature. The OpenAI format has no place for it and most clients drop unknown fields, so the gateway keeps it in Redis under the id of the call.
- *Tool results contain personal data too.* Values inside the JSON are masked and the structure is left alone, so a phone number written as a number does not break it.

**JSON is checked, not hoped for.** Answers are compared with the caller's schema, and tool arguments with the schema of the tool. If they do not fit, the next provider is asked, and the useless answer is still counted as money spent. It does not count against the circuit breaker, because the provider is healthy. A code block around the JSON is simply removed. A 400 about the schema also moves on, because providers support different parts of JSON schema.

Schemas come from strangers, so the checker ignores regular expressions (one bad pattern can block the server for hours), never fetches a `$ref` from the web, and stops counting after 20,000 references.

**Trials may be watched all the time.** An ordinary significance test is made to be read once. Read after every request, it finds differences that are not there. The gateway uses "anytime valid" ranges (Robbins, 1970): the chance that the true failure rate is ever outside its range is at most 2.5% for each line, however often it is checked. A new line is taken off when its range lies completely above the old one, and called as good when it can be at most 5 points worse. The old route stays behind the new line the whole time, so its failures cost nobody an answer. The same `user` always gets the same line.

**The AI engineer cannot make things up, or break things.** It is a LangGraph graph: look, test, reason, propose, then stop. The facts come from the log and from a live test of every line, and ordinary code works out which causes these facts support. A model may look closer with two read-only tools, then chooses one of those causes and one change from a fixed list. After a person says yes, six real requests decide whether the change helped. The state is a database row, so any gateway copy can continue after the decision. Without a real model it follows fixed rules.

**Judging answers fairly.** Models that judge prefer the answer they read first. A replay therefore asks the judge twice with the order swapped, and counts the pair as equal if the verdicts disagree.

**Where the time went.** A profile showed 41% in the HTTP client and 26% in six trips to Redis for each request. Now aiohttp carries the provider calls, the limit and the budget are checked in one script, and scripts of many requests travel together. A single request never waits for others: it leaves at once.

**The design studio does not assume that failures are independent.** An outage hits many requests in the same minute, so all lines draw from the same minute of the log. A call that was overtaken in a race has no end time. Leaving it out would make slow lines look fast, so it counts as "at least this long" (the Kaplan-Meier method from medicine). 40 calls without a failure do not prove 100%, so half a failure is added.

**Alerts watch the speed of failure.** The rule is taken from Google's SRE workbook: a long window shows that it matters, and a short one that it is still going on.

**Without the database, known keys keep working.** Gateways use the last state they have seen for up to an hour. Nobody can change a route in that time anyway.

**Learning router.** A route in `learn_routes` lists models from most trusted to least. Callers send `POST /v1/feedback {"id": "...", "good": true}` after an answer. For each team and kind of task (code, maths, rewrite, chat) the gateway keeps good and bad counts per model and uses Thompson sampling: it draws one plausible quality for each model and picks the cheapest one above `quality_floor`. A model with few votes gets wide draws, so it is still tried sometimes. Old votes fade, so a model that changes is noticed. Without any votes, most traffic stays on the trusted model.

**Overload control.** The gateway learns how many calls each provider can take at once, the way TCP does: up slowly when all goes well, down quickly on slowness or losses. When a provider is full, the request tries the next one, then waits up to a second. Live teams go first, and batch teams can use at most 75% of the places.
- *A long answer is not overload.* Time is judged against the number of tokens, or by the first token for streams, and by the median, so a few slow answers change nothing.
- *A place must never leak.* If a caller vanishes before reading a stream, its place is still returned. There are tests for this, because a leak would slowly stop the whole gateway.

**Not every error causes a fallback.** Timeouts, 5xx, 429 and bad credentials do. A 400 does not, because the request itself is wrong. Gemini returns 400 for an invalid API key, so that case is recognised separately.

**When things go wrong half-way.** These options are off until you switch them on in `config.yaml`; the key works at once.
- *Retries.* When every provider has failed, `retry_rounds` asks them again. The pauses double, half of each is chance, and a hint such as "try again in 2 seconds" is respected. If the hint is longer than the time that is left, the caller hears it at once. All calls for one request share `max_attempts` and one deadline, which a caller can shorten with `x-gateway-timeout-ms`. A call that timed out is never repeated at the same provider, because it may still be writing the first answer.
- *`Idempotency-Key`.* A caller who lost the connection sends the same request with the same key and gets the first answer, without a second bill. Copies that arrive together wait for one call, across gateways. Another payload under the same key is refused (422). The key counts only inside its team, for 24 hours. Neither the key nor the unmasked text is stored.
- *No promise about the provider.* If a gateway dies or a stream breaks in the middle, nobody can know whether the provider billed. The next request with that key is told so (409) and is not sent again by itself.
- *Costs that may still come.* Each call in `gateway.attempts` says `billed`, `possible` or `none`. The highest cost of the unclear ones is reported as `unconfirmed_usd`. The caller does not pay it.

**The trained router** (`gateway/predictor.py`) guesses before the call how likely each model is to be right, and takes the cheapest one above the floor. It sees only the request and how the provider's last calls went. If no model is likely enough, the trusted one is asked. In shadow mode it writes down what it would have chosen, without a single extra call. As a canary it gets a small share, and is taken off by the same "anytime valid" test as a new model. `GET /admin/predictor` compares its guesses with the votes and warns when the traffic has changed.

**Your own GPU server.** The provider type `vllm` speaks the OpenAI format and also reads the server's `/metrics` every 2 seconds. While more than `max_waiting` requests are in its queue, the other providers are asked first. First token, tokens per second, the server's queue and the time added by the gateway are separate numbers in Prometheus and Grafana. Only the stand-in server in `simulator/vllm.py` has been tested; there was no GPU. With one, run `python bench/serving.py --url http://localhost:8000/v1 --model NAME`.

**Streaming falls back only before the first word.** After that the user has already seen text, and a second model would write a different answer. The gateway sends a clear error instead. A stream that closes without a finish reason is treated as cut off, not as complete.

**If Redis is down, requests are refused** (`on_redis_failure: closed`), because spending cannot be checked. Set it to `open` if staying available matters more.

## Tests

`pip install -r requirements-dev.txt && pytest` (needs `redis-server` installed)

292 tests use a real Redis, a provider simulator and two gateways. They check that 60 requests at once across both gateways allow exactly 5 when the limit is 5, that 200 at once never cross a budget, that only one recovery probe goes out, that the provider never receives masked data, that a client leaving mid-stream is still charged, and that one workspace cannot read, change or delete anything in another. The workspace tests also run on Postgres in CI.

## Known limits

- Accounts have no e-mail check and no password reset. Invitations are links that you send yourself.
- Real providers in the console have been tested only against sample replies, not with live keys.
- The design studio knows nothing about the quality of answers, and nothing about a line that was never asked.
- Redis is a single point. Requests are refused while it is away.
- The Kubernetes setup has been tested on one small cluster, not under real traffic.
- The simulated judge only notices answers that give up. For a replay that means something, use a real model as the judge.
- A replay runs inside one gateway. If that one restarts, the replay stops and must be started again.
- Text only. Images and audio are refused with a clear error, not silently dropped.
- An answer that must be JSON is sent in one piece even when streaming, because it can be checked only when it is complete.
- Trials assume that requests are alike over time and do not depend on each other. A real outage breaks that a little: ten failures in a row count as ten pieces of evidence.
- Holds use an estimate of input tokens (bytes ÷ 3). A prompt with unusually dense tokens can go slightly past a budget.
- A provider may still charge for a call that timed out here. That cost is reported as `unconfirmed_usd`, but not taken from the budget.
- The trained router has learned only from simulated answers. Do not switch it on for real models before training it on a real run.
- The `vllm` provider has not been used with a real vLLM server yet.
- OpenAI and Anthropic adapters are included but have been tested only against sample replies.
- Masking finds patterns, not meaning. Names, addresses and numbers written in words are not hidden.
- Hedge timing is learned from recent answers whatever their length, so a route that mixes very short and very long answers will hedge more than it needs to.
- Learning needs votes. The kind of task is guessed from English keywords; send `x-gateway-task` for other languages or to be exact.
- Votes are trusted as they are. A team that votes badly harms only its own routing.
- Concurrency limits are learned by each gateway copy separately.
- Cached answers do not count towards the rate limit.
- Prices in `config.yaml` are typed by hand and must be updated when providers change them.

## Files

| Path | What it does |
|---|---|
| `gateway/main.py` | API, holding and settling money, streaming |
| `gateway/router.py` | Failover and hedging |
| `gateway/structured.py` | Checks JSON answers and tool arguments |
| `gateway/releases.py` | Trials of new models and their statistics |
| `gateway/signatures.py` | Remembers Gemini's tool call signatures |
| `gateway/privacy.py` | Hides and restores personal data |
| `gateway/cache.py` | Shared cache |
| `gateway/learner.py` | Learns which model is good enough |
| `workspaces/google.py` | Sign in with Google |
| `workspaces/company.py` | Companies: people, their own keys and budgets, plans, and what the host may change |
| `workspaces/host.py` | The host's page: all accounts and their use. Set `HOST_EMAILS` to the Google address of the host |
| `workspaces/notify.py` | E-mails to the host about new accounts and sign-ins. Needs `RESEND_API_KEY` |
| `workspaces/second.py` | Two-step sign-in with codes from a phone |
| `workspaces/profile.py` | The account page: photo, name and contact details |
| `gateway/idempotency.py` | One answer and one bill for a repeated request |
| `gateway/predictor.py` | The trained router: shadow, canary, drift |
| `gateway/local.py` | Watches the queue of your own vLLM servers |
| `gateway/activity.py` | Numbers for the monitoring page |
| `gateway/limiter.py` | Overload control and priorities |
| `gateway/batch.py` | Sends Redis scripts of many requests together |
| `gateway/http.py` | HTTP client for provider calls |
| `gateway/providers.py` | Gemini, OpenAI/Ollama/vLLM and Anthropic formats |
| `gateway/lua/` | Atomic Redis scripts |
| `workspaces/` | Console backend: accounts, encrypted keys, routes, request history |
| `workspaces/planner.py` | Predicts how other designs of a route would behave |
| `workspaces/objectives.py` | Reliability targets and error budgets |
| `spec/` | TLA+ models of the budget and the breaker |
| `deploy/` | Kubernetes setup |
| `workspaces/engineer.py` | The AI engineer |
| `workspaces/replay.py` | Replays and the judge |
| `agent/` | LangGraph agent that runs through the gateway |
| `web/` | React website, with the console in `web/src/console` |
| `web/src/scene/` | The 3D railway yard, driven by real requests |
| `simulator/` | Fake providers that can be broken on purpose |
| `bench/` | Load tests, and `bench/real.py`, which asks the deployed gateway real questions |
| `evals/` | Compares routing policies on graded tasks, with a hard budget for real calls |

## Licence

[MIT](LICENSE): you may use, change and share this code, also in products, if you keep the copyright notice. It comes without any warranty.

## Author

[V. Hemanth Kumar](https://github.com/hemanthkumar1012)
