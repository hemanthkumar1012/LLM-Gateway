import { useEffect, useRef, useState } from 'react'
import { ask, demoKeys, getStatus, setProviderMode } from '../api'
import TrainGraph from '../charts/TrainGraph'
import { drills, judge, report, summary } from '../drills'
import { useGateway } from '../gateway'
import { repo } from '../pages/HowItWorks'
import { providers } from '../providers'

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const request = () => ask({ key: demoKeys.search, route: 'demo', prompt: 'Is my order on the way?', maxTokens: 60 })
const setAll = (faults) => Promise.all(providers.map((p) => setProviderMode(p.name, faults[p.name] ?? 'ok')))

// A line that the last drill closed opens again only after a successful test request. Without this
// wait, the next drill would pass because the broken provider is not asked at all.
async function heal(stopped) {
  await setAll({})
  const until = performance.now() + 60000
  while (performance.now() < until && !stopped()) {
    const { targets } = await getStatus()
    const states = providers.map((p) => targets.find((t) => t.id === p.target)?.breaker)
    if (states.every((s) => s === 'closed')) return true
    if (!states.includes('open')) {
      // Requests go to the first open line, so a closed one behind it is reached only while those in front fail.
      const inFront = states[0] === 'closed' ? Object.fromEntries(providers.slice(0, states.indexOf('half_open')).map((p) => [p.name, 'error'])) : {}
      await setAll(inFront)
      await Promise.all(providers.map(() => request().catch(() => {}))) // one test for each line
      await setAll({})
    }
    await pause(700)
  }
  return false
}

export default function Drills() {
  const { status, refresh } = useGateway()
  const [chosen, setChosen] = useState(drills[0])
  const [state, setState] = useState('idle') // idle, preparing, running, done
  const [runs, setRuns] = useState([])
  const [results, setResults] = useState({}) // drill id -> { runs, when }
  const [problem, setProblem] = useState('')
  const [copied, setCopied] = useState(false)
  const turn = useRef(0) // a new number stops the drill that is running

  // Whatever happens, the providers are repaired when the visitor leaves.
  useEffect(() => () => { if (turn.current % 2) { turn.current += 1; setAll({}).catch(() => {}) } }, [])

  const busy = state === 'preparing' || state === 'running'
  const shown = busy ? runs : results[chosen.id]?.runs ?? []
  const verdicts = state !== 'running' && shown.length ? judge(chosen, shown) : null
  const totals = shown.length ? summary(shown) : null

  async function start() {
    const mine = turn.current + 1
    turn.current = mine
    const stopped = () => turn.current !== mine
    setProblem('')
    setCopied(false)
    setRuns([])
    setState('preparing')
    const found = []
    try {
      // Start from a healthy system, or the drill would measure the one before it.
      const healthy = await heal(stopped)
      if (stopped()) return
      if (!healthy) throw new Error('The lines did not recover in a minute. Another visitor may be testing at the moment. Try again shortly.')
      for (let i = 0; i < 12 && !stopped(); i++) await request() // the gateway learns what a normal wait is
      if (stopped()) return
      await setAll(chosen.faults)
      setState('running')
      const began = performance.now()
      const jobs = []
      for (let i = 0; i < chosen.requests && !stopped(); i++) {
        const t = performance.now() - began
        jobs.push(request().catch((e) => ({ attempts: e.attempts, error: e.message })).then((result) => {
          if (stopped()) return
          if (!result.attempts) { setProblem(result.error); return } // refused by a limit: this says nothing about the drill
          const run = { ...result, t, number: i }
          found.push(run)
          found.sort((a, b) => a.t - b.t)
          setRuns([...found])
        }))
        if (chosen.everyMs) await pause(chosen.everyMs)
      }
      await Promise.all(jobs)
      if (stopped()) return
      if (found.length) setResults((all) => ({ ...all, [chosen.id]: { runs: found, when: new Date().toLocaleString() } }))
      setState('done')
    } catch (e) {
      setProblem(e.message)
      setState('idle')
    } finally {
      if (!stopped()) turn.current += 1
      await setAll({}).catch(() => {})
      refresh()
    }
  }

  function stop() {
    turn.current += 1
    setState('idle')
  }

  const span = Math.max(1000, ...shown.map((r) => r.t + Math.max(0, ...r.attempts.map((a) => (a.outcome === 'overtaken' ? 0 : a.at + a.ms)))))

  return (
    <section className="drills" aria-labelledby="drills-title">
      <h2 id="drills-title">Failure drills</h2>
      <p className="drills-lead">A design is only a claim until somebody breaks it. Each drill says first what must happen, then breaks the running gateway and measures it.</p>

      <div className="drill-body">
        <ol className="drill-list">
          {drills.map((d) => {
            const r = results[d.id]
            const passed = r && judge(d, r.runs).every((v) => v.good)
            return (
              <li key={d.id}>
                <button aria-pressed={d === chosen} disabled={busy} onClick={() => { setChosen(d); setCopied(false) }}>
                  {d.title}
                  <span className={r ? (passed ? 'good' : 'bad') : ''}>{r ? (passed ? 'Passed' : 'Failed') : 'Not run yet'}</span>
                </button>
              </li>
            )
          })}
        </ol>

        <div className="drill">
          <dl>
            <div><dt>The risk</dt><dd>{chosen.risk}</dd></div>
            <div><dt>The design</dt><dd>{chosen.design} <a href={`${repo}/blob/main/${chosen.proof}`}>{chosen.proof}</a></dd></div>
            <div><dt>Its price</dt><dd>{chosen.price}</dd></div>
          </dl>
          <div className="actions">
            {busy
              ? <button onClick={stop}>Stop the drill</button>
              : <button className="primary" onClick={start} disabled={!status}>{results[chosen.id] ? 'Run it again' : `Send ${chosen.requests} real requests`}</button>}
            <span role="status">{state === 'preparing' ? 'Waiting until every line is open. This takes a few seconds, or up to 40 if a provider was silent.' : state === 'running' ? `${runs.length} of ${chosen.requests} finished` : ''}</span>
          </div>
          {problem && <p className="problem" role="alert">{problem}</p>}
        </div>
      </div>

      {shown.length > 0 && (
        <>
          <TrainGraph runs={shown} span={span} />
          <p className="graph-note">Every line is one call. It leaves the gateway at the top and ends when the provider answers. Red crosses are calls that failed or were overtaken. Grey dots are calls that were no longer needed, because another provider answered first.</p>
        </>
      )}

      <table className="verdicts">
        <thead><tr><th>Expected before the drill</th><th>Measured</th><th>Result</th></tr></thead>
        <tbody>
          {(verdicts ?? chosen.checks).map((c) => (
            <tr key={c.text}><td>{c.text}</td><td>{verdicts ? c.value : ''}</td><td className={verdicts ? (c.good ? 'good' : 'bad') : ''}>{verdicts ? (c.good ? 'Pass' : 'Fail') : 'Waiting'}</td></tr>
          ))}
        </tbody>
      </table>
      {verdicts && totals && (
        <div className="drill-end">
          <p>{totals.sent} requests, {totals.calls} provider calls. Answered by {Object.entries(totals.by).map(([name, n]) => `${name} ${n}`).join(', ')}.</p>
          <button onClick={() => navigator.clipboard.writeText(report(chosen, shown, results[chosen.id].when)).then(() => setCopied(true))}>{copied ? 'Copied' : 'Copy the report'}</button>
        </div>
      )}
      <p className="drills-note">Waiting times are measured inside the gateway. All visitors share these simulated providers, so another visitor can disturb a drill. The providers are repaired at the end.</p>
    </section>
  )
}
