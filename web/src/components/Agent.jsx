import { useEffect, useRef, useState } from 'react'
import { runAgent } from '../api'
import { byTarget, describe } from '../providers'

const steps = { plan: 'Plan', write: 'Write', check: 'Check' }
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

function route(path) {
  return path.split(', ').filter(Boolean).map((part) => {
    const [target, outcome] = part.split('=')
    return { target, outcome, title: byTarget(target)?.title ?? target }
  })
}

export default function Agent() {
  const [complaint, setComplaint] = useState('My order is five days late and nobody answers the phone.')
  const [breakProvider, setBreakProvider] = useState(true)
  const [log, setLog] = useState([])
  const [current, setCurrent] = useState(null)
  const [running, setRunning] = useState(false)
  const abort = useRef(null)

  useEffect(() => () => abort.current?.abort(), [])

  async function start(event) {
    event.preventDefault()
    abort.current = new AbortController()
    setRunning(true)
    setLog([])
    // The simulated steps finish in milliseconds, so they are shown one at a time.
    let shown = Promise.resolve()
    const show = (item) => {
      shown = shown.then(async () => {
        if (abort.current.signal.aborted) return
        if (item.status === 'started') {
          setCurrent(item.step)
          await pause(600)
        } else {
          setLog((all) => [...all, item])
          await pause(item.status === 'finished' ? 500 : 900)
        }
      })
    }
    try {
      await runAgent({ complaint, breakProvider, signal: abort.current.signal }, show)
    } catch (error) {
      show({ status: 'failed', text: error.message })
    }
    await shown
    setCurrent(null)
    setRunning(false)
  }

  const finished = log.at(-1)?.status === 'done'
  const reply = log.findLast((item) => item.step === 'write')?.text
  const survived = log.some((item) => item.status === 'provider_broken')

  return (
    <section id="agent" className="agent">
      <div className="agent-text">
        <h2>An agent that keeps working</h2>
        <p>
          This LangGraph agent answers a customer complaint. It plans, writes, checks its own reply, and rewrites
          until the check passes. Every step is one call through the gateway, so the agent has no code for failures.
        </p>
        <form onSubmit={start}>
          <label htmlFor="complaint">Customer complaint</label>
          <textarea id="complaint" required maxLength={1000} value={complaint} onChange={(e) => setComplaint(e.target.value)} />
          <label className="check">
            <input type="checkbox" checked={breakProvider} onChange={(e) => setBreakProvider(e.target.checked)} /> Break Alpha after the first step
          </label>
          <button className="primary" disabled={running}>{running ? 'Agent is working' : 'Run the agent'}</button>
        </form>
        <p className="quiet small">The simulator plays back prepared replies. To run it on Gemini, add a key and send the route “smart” to /demo/agent.</p>
      </div>

      <div className="agent-run">
        <ol className="loop" aria-label="Steps of the agent">
          {Object.entries(steps).map(([step, title]) => (
            <li key={step} className={current === step ? 'active' : log.some((l) => l.step === step) ? 'visited' : ''}>{title}</li>
          ))}
        </ol>
        <p className="loop-note">If the check fails, the agent goes back to Write.</p>

        <ol className="log" aria-live="polite">
          {log.length === 0 && <li className="quiet">Run the agent to see each step and which provider answered it.</li>}
          {log.map((item, i) => <LogItem key={i} item={item} />)}
        </ol>

        {finished && (
          <div className="letter">
            <h3>{survived ? 'Finished, even though Alpha stopped answering' : 'Finished'}</h3>
            <p>{reply}</p>
          </div>
        )}
      </div>
    </section>
  )
}

function LogItem({ item }) {
  if (item.status === 'done') return null
  if (item.status === 'provider_broken') return <li className="broken">Alpha stops answering</li>
  if (item.status === 'failed') return <li className="broken">{item.text}</li>
  return (
    <li>
      <strong>{steps[item.step]}</strong>
      <span className="path">
        {route(item.path).map((stop, i) => (
          <span key={i} className={stop.outcome === 'ok' ? 'stop good' : 'stop'}>{stop.title} {describe(stop.outcome)}</span>
        ))}
      </span>
      {item.step !== 'write' && <p>{item.text}</p>}
    </li>
  )
}
