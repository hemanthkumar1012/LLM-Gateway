// The parts of the system, where they stand on a wide and on a narrow screen, and six stories about them.
export const parts = {
  app: { name: 'Your app', wide: [70, 300], tall: [200, 34], note: 'Uses the OpenAI library. Only the address is different.' },
  door: { name: 'Load balancer', wide: [270, 300], tall: [200, 116], note: 'Sends requests to healthy gateways only.' },
  g1: { name: 'Gateway 1', wide: [500, 160], tall: [70, 212], note: 'Keeps no state of its own, so any copy can be lost or added at any time.' },
  g2: { name: 'Gateway 2', wide: [500, 300], tall: [200, 212], note: 'Keeps no state of its own, so any copy can be lost or added at any time.' },
  g3: { name: 'Gateway 3', wide: [500, 440], tall: [330, 212], note: 'Keeps no state of its own, so any copy can be lost or added at any time.' },
  redis: { name: 'Redis', wide: [760, 66], tall: [90, 336], note: 'Budgets, limits, circuit breakers, cache and trial numbers. Every change is one atomic script.' },
  log: { name: 'Postgres', wide: [760, 534], tall: [310, 336], note: 'Workspaces, routes, encrypted keys, the request log and incidents.' },
  alpha: { name: 'Provider A', wide: [1090, 160], tall: [70, 462], color: 'var(--alpha)', note: 'Any of Gemini, OpenAI, Anthropic, Groq, OpenRouter, DeepSeek or a local model.' },
  beta: { name: 'Provider B', wide: [1090, 300], tall: [200, 462], color: 'var(--beta)', note: 'The backup. It is also asked when the first one is slower than usual.' },
  gamma: { name: 'Provider C', wide: [1090, 440], tall: [330, 462], color: 'var(--gamma)', note: 'The last resort, or a new model on trial.' },
}
export const tracks = [
  ['app', 'door'], ['door', 'g1'], ['door', 'g2'], ['door', 'g3'],
  ...['g1', 'g2', 'g3'].flatMap((g) => [[g, 'redis'], [g, 'log'], [g, 'alpha'], [g, 'beta'], [g, 'gamma']]),
]

// path: the parts that the signal passes in this step. dead: parts that do not work now.
export const stories = [
  ['One request', [
    { path: ['app', 'door', 'g2'], title: 'It arrives', text: 'The key is checked and personal data is replaced by markers. No provider ever sees an e-mail address or a card number.', proof: 'gateway/privacy.py' },
    { path: ['g2', 'redis'], title: 'The money is held', text: 'One script checks the rate limit and the budget and holds the highest possible cost. It happens in one step, so 200 requests at once cannot all see the same money.', proof: 'gateway/lua/open.lua' },
    { path: ['g2', 'alpha'], title: 'The first line is asked', text: 'Its breaker is closed and it has a free place, so it gets the request in its own format.', proof: 'gateway/router.py' },
    { path: ['alpha', 'g2', 'door', 'app'], title: 'The answer goes back', text: 'If a schema was asked for, the answer is checked against it first. Personal data is put back in.', proof: 'gateway/structured.py' },
    { path: ['g2', 'redis'], title: 'The bill is settled', text: 'The real cost replaces the hold.', proof: 'gateway/lua/close.lua' },
    { path: ['g2', 'log'], title: 'The log is written', text: 'In the background and in groups, so a slow database never slows an answer.', proof: 'workspaces/service.py' },
  ]],
  ['A provider goes silent', [
    { path: ['g2', 'alpha'], dead: ['alpha'], title: 'No answer', text: 'The provider accepts the request and says nothing. This is worse than an error, because nobody knows yet that something is wrong.', proof: 'simulator/app.py' },
    { path: ['g2', 'beta', 'g2'], dead: ['alpha'], title: 'A second line joins', text: 'After one and a half times the usual slow answer, the next line is asked too. The first answer wins.', proof: 'gateway/router.py' },
    { path: ['g2', 'redis'], dead: ['alpha'], title: 'The loser counts as a failure', text: 'The slow call is cancelled before it could time out. Without this rule, racing would hide the outage from the breaker.', proof: 'gateway/router.py' },
    { path: ['redis', 'g1', 'redis', 'g3'], dead: ['alpha'], title: 'All copies stop asking', text: 'The breaker is shared. What one gateway learns, every gateway knows on its next request.', proof: 'gateway/lua/breaker_report.lua' },
    { path: ['g3', 'alpha', 'g3'], title: 'One request tests the line', text: 'Every five seconds exactly one request may try again. If it is answered, the line is open for everyone.', proof: 'spec/Breaker.tla' },
  ]],
  ['A server dies', [
    { path: ['app', 'door', 'g1', 'alpha'], title: 'A request is on its way', text: 'The money is held and the provider is writing. It will send a bill for this, whatever happens next.', proof: 'gateway/main.py' },
    { path: ['door', 'g1'], dead: ['g1'], title: 'The gateway is gone', text: 'The connection breaks. The hold stays in Redis, because nobody is left to settle it.', proof: 'bench/chaos.py' },
    { path: ['app', 'door', 'g3', 'beta', 'g3', 'door', 'app'], dead: ['g1'], title: 'The client tries again', text: 'The OpenAI library repeats a broken request by itself. Another gateway answers. Nothing has to be moved, because the dead one kept nothing.', proof: 'bench/chaos.py' },
    { path: ['g3', 'redis'], dead: ['g1'], title: 'The lost hold is charged', text: 'Holds expire. This one is charged in full, because the provider may have finished. The first version gave the money back, and a model checker showed how that crosses the budget.', proof: 'spec/Budget.tla' },
  ]],
  ['Redis goes away', [
    { path: ['g2', 'redis'], dead: ['redis'], title: 'Spending cannot be checked', text: 'New requests are refused with a clear message to try again. An unlimited bill would be worse than a short break.', proof: 'gateway/main.py' },
    { path: ['door', 'g2'], dead: ['redis'], title: 'The gateways stay alive', text: 'They report “not ready” but are not restarted. Restarting them all would not bring Redis back.', proof: 'deploy/base/gateway.yaml' },
    { path: ['redis', 'g1'], title: 'Redis reads its log', text: 'Every change was on disk. Budgets, holds and breakers continue where they stopped.', proof: 'deploy/base/redis.yaml' },
    { path: ['app', 'door', 'g2', 'beta', 'g2', 'door', 'app'], title: 'Clients try again', text: 'In the load test a killed Redis was back after one second, and every request was answered on the second or third try.', proof: 'bench/chaos.json' },
  ]],
  ['A new model', [
    { path: ['log', 'g2', 'gamma', 'g2'], title: 'Yesterday’s questions', text: 'The new model answers questions from the log. A judge compares both answers twice, with the order swapped.', proof: 'workspaces/replay.py' },
    { path: ['app', 'door', 'g2', 'gamma'], title: 'A small share of real traffic', text: 'The same user always gets the same model. If it fails, the old line answers, so nobody pays for the experiment.', proof: 'gateway/releases.py' },
    { path: ['g2', 'redis'], title: 'Judged after every request', text: 'The statistics stay right however often you look. An ordinary test would throw out a good model in one of four trials.', proof: 'bench/releases.py' },
    { path: ['redis', 'g2', 'log'], title: 'Taken off, or put first', text: 'If it is worse it goes by itself. If the error budget of the route is used up, no trial may start at all.', proof: 'workspaces/objectives.py' },
  ]],
  ['The AI engineer', [
    { path: ['redis', 'g2'], dead: ['alpha'], title: 'It is woken by the breaker', text: 'A line has just closed. The engineer starts by itself.', proof: 'workspaces/engineer.py' },
    { path: ['log', 'g2'], dead: ['alpha'], title: 'It reads what happened', text: 'Failures, waiting times and saved requests of the last 15 minutes.', proof: 'workspaces/engineer.py' },
    { path: ['g2', 'alpha', 'g2', 'beta', 'g2', 'gamma'], dead: ['alpha'], title: 'It tests every line', text: 'Code works out which causes the facts support. The model may only choose among those.', proof: 'workspaces/engineer.py' },
    { path: ['g2', 'log'], dead: ['alpha'], title: 'A person says yes', text: 'The suggested change waits in the database, so any gateway can continue with it.', proof: 'tests/test_engineer.py' },
    { path: ['g2', 'beta', 'g2'], dead: ['alpha'], title: 'It checks its own work', text: 'Six real requests must do better than before. If they do not, the change is taken back.', proof: 'tests/test_engineer.py' },
  ]],
]

export const failures = [
  ['One provider', 'Nothing. The slowest answers take about 0.2 s instead of 0.1 s.', 'The next line answers, the breaker closes the bad one.'],
  ['All providers', 'An error within seconds, not a minute of waiting.', 'Breakers are open, so nothing is asked in vain. The AI engineer names the cause.'],
  ['One gateway', 'Requests that were on the way are repeated by the client library.', 'The others take over. Holds of the lost requests are charged.'],
  ['Redis', 'A short wait, or an error if the client does not try again.', 'Requests are refused until spending can be checked again.'],
  ['Postgres', 'Nothing, for keys that were used shortly before. Unknown keys are refused, and the console does not open.', 'Gateways keep the last known keys and routes for up to an hour. Some entries of the request log are lost.'],
  ['The clock of a server', 'Nothing.', 'All limits use the clock of Redis, so gateways never need to agree on the time.'],
]
