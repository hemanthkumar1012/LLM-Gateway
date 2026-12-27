// Failure drills. Each one says what should happen before it starts, and is then judged by what
// the gateway really recorded. Nothing here is simulated in the browser.
import { describe, titleOf } from './providers.js'

const NOT_ASKED = ['breaker_open', 'busy', 'deadline']
export const asked = (attempt) => !NOT_ASKED.includes(attempt.outcome)
export const winner = (run) => run.attempts.find((a) => a.outcome === 'ok')

// Until the answer, or until the last provider gave up. Measured in the gateway, without the way to the browser.
export function waited(run) {
  const won = winner(run)
  return won ? won.at + won.ms : Math.max(0, ...run.attempts.map((a) => a.at + a.ms))
}

export function slowest5(runs) {
  const times = runs.map(waited).sort((a, b) => a - b)
  return times[Math.min(times.length - 1, Math.floor(times.length * 0.95))]
}

const answered = (runs) => (100 * runs.filter(winner).length) / runs.length
const lastThird = (runs) => runs.slice(-Math.ceil(runs.length / 3))

const everyoneAnswered = { text: 'At least 99% of requests are answered', of: (runs) => answered(runs), good: (v) => v >= 99, show: (v) => `${Number(v.toFixed(1))}%` }
const within = (ms, text = `The slowest 5% wait at most ${ms / 1000} s`) => ({ text, of: slowest5, good: (v) => v <= ms, show: (v) => `${v} ms` })
const leftAlone = (targets, text) => ({
  text,
  of: (runs) => { const late = lastThird(runs); return (100 * late.filter((r) => r.attempts.some((a) => targets.includes(a.target) && asked(a))).length) / late.length },
  good: (v) => v <= 25,
  show: (v) => `${Math.round(v)}% of late requests still asked`,
})

const ALPHA = 'sim-alpha/fast'
const BETA = 'sim-beta/cheap'
const GAMMA = 'sim-gamma/local'

// The two drills with a silent provider end before the breaker's first recovery test, 5 s after it opens.
// That test would hang too, and keep the line closed for up to 30 s after the drill.
export const drills = [
  {
    id: 'silent', title: 'The first model goes silent', faults: { alpha: 'hang' }, requests: 28, everyMs: 200,
    risk: 'The worst kind of failure: the connection stays open and no error ever comes, so a simple retry never starts.',
    design: 'A second provider is asked when the first is later than usual. Being overtaken counts as a failure, so the breaker opens without a single timeout.',
    price: 'Up to 10% more calls over time, and more than that in the first seconds of a failure.', proof: 'gateway/router.py',
    checks: [everyoneAnswered, within(1500), leftAlone([ALPHA], 'It is soon left alone')],
  },
  {
    id: 'limited', title: 'The first model refuses work', faults: { alpha: 'ratelimit' }, requests: 36, everyMs: 200,
    risk: 'Asking again at once makes a rate limit last longer, and every client that does it adds to the crowd.',
    design: 'The next provider answers. The breaker respects the pause that the provider asks for.',
    price: 'The backup has its own price and quality.', proof: 'gateway/providers.py',
    checks: [everyoneAnswered, within(1000), leftAlone([ALPHA], 'It gets time to recover')],
  },
  {
    id: 'two', title: 'Two providers fail at once', faults: { alpha: 'error', beta: 'hang' }, requests: 28, everyMs: 200,
    risk: 'Backups often share a cloud region with the provider they replace, so failures come in pairs.',
    design: 'Three providers, each with its own breaker. One failure never uses up the patience meant for another.',
    price: 'A third provider to pay, test and keep keys for.', proof: 'spec/Breaker.tla',
    checks: [everyoneAnswered, within(3000), leftAlone([ALPHA, BETA], 'Both are soon left alone')],
  },
  {
    id: 'all', title: 'Every provider is down', faults: { alpha: 'error', beta: 'error', gamma: 'error' }, requests: 24, everyMs: 200,
    risk: 'Nothing can answer now. The danger is a queue of waiting users that also takes down the app in front.',
    design: 'Fail fast and say so. Closed lines are not asked, and one test request at a time looks for a recovery.',
    price: 'Users see an error, but at once and with a reason.', proof: 'gateway/lua/breaker_acquire.lua',
    checks: [
      within(1000, 'The slowest 5% are told within 1 s'),
      leftAlone([ALPHA, BETA, GAMMA], 'Providers are not flooded while they recover'),
    ],
  },
  {
    id: 'crowd', title: 'Thirty people at once', faults: {}, requests: 30, everyMs: 0,
    risk: 'Too many calls at once make a healthy provider slow for everybody.',
    design: 'Each provider has a number of places that grows and shrinks with its speed. When the first is full, the next request goes to the second.',
    price: 'Some answers come from the second choice.', proof: 'gateway/limiter.py',
    checks: [everyoneAnswered, within(2000)],
  },
]

export const judge = (drill, runs) => drill.checks.map((c) => {
  const value = c.of(runs)
  return { text: c.text, value: c.show(value), good: c.good(value) }
})

export function summary(runs) {
  const by = {}
  for (const r of runs) { const w = winner(r); const name = w ? titleOf(w.target) : 'Nobody'; by[name] = (by[name] ?? 0) + 1 }
  return {
    sent: runs.length,
    answered: runs.filter(winner).length,
    rescued: runs.filter((r) => winner(r) && r.attempts.filter(asked).length > 1).length,
    calls: runs.reduce((n, r) => n + r.attempts.filter(asked).length, 0),
    by,
  }
}

export function report(drill, runs, when) {
  const s = summary(runs)
  const verdicts = judge(drill, runs)
  return [
    `# Failure drill: ${drill.title}`, '',
    `${when}. ${s.sent} real requests to the public demo of LLM Gateway, with simulated providers.`, '',
    `Risk: ${drill.risk}`, `Design: ${drill.design}`, `Price: ${drill.price}`, '',
    '| Expected | Measured | Result |', '|---|---|---|',
    ...verdicts.map((v) => `| ${v.text} | ${v.value} | ${v.good ? 'pass' : 'FAIL'} |`), '',
    `Answered by: ${Object.entries(s.by).map(([name, n]) => `${name} ${n}`).join(', ')}. Provider calls: ${s.calls}.`,
  ].join('\n')
}

// Why a request went the way it did, step by step, from its own record.
export function explain(run) {
  const { attempts } = run
  if (run.fromCache) return [{ title: 'The cache answered', text: 'The same question was answered a short time ago, so no provider was asked and nothing was paid.' }]
  return attempts.map((a, i) => {
    const name = titleOf(a.target)
    const next = attempts.slice(i + 1).find(asked)
    const first = i === 0
    switch (a.outcome) {
      case 'ok':
        return { good: true, title: `${name} answered`, text: first ? `It is first in the order and its line is open. The answer took ${a.ms} ms.` : `It was asked after ${a.at} ms and needed ${a.ms} ms, so the user waited ${a.at + a.ms} ms in all.` }
      case 'overtaken':
        return { title: `${name} was too slow`, text: `${next ? `After ${next.at - a.at} ms without an answer, ${titleOf(next.target)} was asked too. ` : ''}Losing the race counts as a failure, so a silent provider cannot hide from the breaker.` }
      case 'still_checking':
        return { title: `${name} was on a test run`, text: 'Its line was closed and this request tested it. The test goes on in the background, while another provider answers the user.' }
      case 'breaker_open':
        return { title: `${name} was not asked`, text: 'Its line is closed after repeated failures. Skipping it costs no time, and gives it a chance to recover.' }
      case 'busy':
        return { title: `${name} was full`, text: 'All its places were taken. Waiting there would be slower than asking the next one.' }
      case 'timeout':
        return { title: `${name} did not answer`, text: `The gateway gave up after ${a.ms} ms and went on.` }
      case 'cancelled':
        return { title: `${name} was not needed`, text: 'Another provider was quicker, so this call was stopped.' }
      case 'rate_limited':
        return { title: `${name} refused`, text: 'It has too much work. The next provider is asked at once, and this one is not asked again straight away.' }
      default:
        return { title: `${name}: ${describe(a.outcome)}`, text: `The failure came back after ${a.ms} ms, before anything reached the user, so changing provider is invisible.` }
    }
  })
}
