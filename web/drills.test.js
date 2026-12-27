import assert from 'node:assert/strict'
import { test } from 'node:test'
import { drills, explain, judge, report, slowest5, summary, waited } from './src/drills.js'

const ok = (target, at = 0, ms = 80) => ({ target, outcome: 'ok', at, ms })
const run = (...attempts) => ({ attempts })
const silent = drills.find((d) => d.id === 'silent')
const A = 'sim-alpha/fast'
const B = 'sim-beta/cheap'

test('the wait ends with the answer, not with the slowest call', () => {
  assert.equal(waited(run({ target: A, outcome: 'overtaken', at: 0, ms: 900 }, ok(B, 120, 80))), 200)
  assert.equal(waited(run({ target: A, outcome: 'http_503', at: 0, ms: 5 }, { target: B, outcome: 'timeout', at: 5, ms: 300 })), 305)
  assert.equal(waited(run()), 0)
})

test('one very slow request in twenty is seen', () => {
  assert.equal(slowest5([...Array(19).fill(run(ok(A))), run(ok(A, 0, 5000))]), 5000)
})

test('a drill fails when users are lost, when they wait, or when a dead provider is still asked', () => {
  const good = [...Array(6).fill(run({ target: A, outcome: 'overtaken', at: 0, ms: 200 }, ok(B, 120))), ...Array(30).fill(run({ target: A, outcome: 'breaker_open', at: 0, ms: 0 }, ok(B)))]
  assert.deepEqual(judge(silent, good).map((v) => v.good), [true, true, true])
  const lost = [...good.slice(1), run({ target: A, outcome: 'timeout', at: 0, ms: 400 })]
  assert.equal(judge(silent, lost)[0].good, false)
  assert.equal(judge(silent, good.map(() => run(ok(B, 1600))))[1].good, false)
  assert.equal(judge(silent, good.map(() => run({ target: A, outcome: 'overtaken', at: 0, ms: 200 }, ok(B, 120))))[2].good, false)
})

test('skipped providers are not counted as calls', () => {
  const s = summary([run({ target: A, outcome: 'breaker_open', at: 0, ms: 0 }, ok(B)), run({ target: A, outcome: 'http_503', at: 0, ms: 2 }, ok(B, 2))])
  assert.deepEqual([s.sent, s.answered, s.rescued, s.calls, s.by], [2, 2, 1, 3, { 'Gemini 3.5 Flash-Lite (simulated)': 2 }])
})

test('the report never hides a failure', () => {
  assert.match(report(silent, [run({ target: A, outcome: 'timeout', at: 0, ms: 9000 })], 'today'), /0% \| FAIL/)
})

test('every step of a request is explained', () => {
  const steps = explain(run({ target: A, outcome: 'overtaken', at: 0, ms: 210 }, ok(B, 130, 80)))
  assert.match(steps[0].text, /After 130 ms without an answer, Gemini 3\.5 Flash-Lite \(simulated\) was asked too/)
  assert.match(steps[1].text, /waited 210 ms in all/)
  for (const outcome of ['still_checking', 'breaker_open', 'busy', 'timeout', 'cancelled', 'rate_limited', 'http_503', 'something_new']) {
    const [step] = explain(run({ target: A, outcome, at: 0, ms: 3 }))
    assert.ok(step.title.startsWith('Gemini 3.8 Flash') && step.text.length > 20, outcome)
  }
})
