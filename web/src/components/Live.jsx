import { useEffect, useRef, useState } from 'react'
import { ask, demoKeys, getLearned, getProviderModes, getStatus, sendFeedback, setProviderMode } from '../api'
import { byTarget, describe, money } from '../providers'
import Junction from './Junction'

const examples = {
  plain: 'Explain what a circuit breaker does, in two lines.',
  personal: 'Write to ravi@example.in. My Aadhaar is 2345 6789 0124 and my phone is +91 98765 43210.',
}
const kinds = { EMAIL: 'email', AADHAAR: 'Aadhaar number', PHONE: 'phone number', PAN: 'PAN', CARD: 'card number' }

export default function Live() {
  const [status, setStatus] = useState(null)
  const [learned, setLearned] = useState([])
  const [providerModes, setProviderModes] = useState({})
  const [prompt, setPrompt] = useState(examples.plain)
  const [route, setRoute] = useState('demo')
  const [hideData, setHideData] = useState(true)
  const [useCache, setUseCache] = useState(false)
  const [runs, setRuns] = useState([])
  const [busy, setBusy] = useState(false)
  const [voted, setVoted] = useState('')
  const number = useRef(0)
  const greeted = useRef(false)

  // The support team's key has personal data masking switched on in config.yaml.
  const key = hideData ? demoKeys.support : demoKeys.search
  const latest = runs.at(-1)

  async function refresh() {
    try {
      const [nextStatus, nextLearned, simulator] = await Promise.all([getStatus(), getLearned(), getProviderModes()])
      setStatus(nextStatus)
      setLearned(nextLearned)
      setProviderModes(Object.fromEntries(Object.entries(simulator).map(([name, s]) => [name, s.mode])))
      return true
    } catch {
      setStatus(null)
      return false
    }
  }

  useEffect(() => {
    let timer
    const loop = async () => {
      const connected = document.hidden ? greeted.current : await refresh()
      if (connected && !greeted.current) {
        greeted.current = true
        send(1)
      }
      timer = setTimeout(loop, connected ? 6000 : 3000)
    }
    loop()
    return () => clearTimeout(timer)
  }, [])

  async function changeMode(name, mode) {
    setProviderModes((all) => ({ ...all, [name]: mode }))
    try {
      await setProviderMode(name, mode)
    } finally {
      refresh()
    }
  }

  async function send(count) {
    setBusy(true)
    setVoted('')
    const one = async () => {
      let result
      try {
        // The crowd uses the search team's key: it has the higher request limit.
        result = await ask({ key: count > 1 ? demoKeys.search : key, route, prompt, useCache })
      } catch (error) {
        result = { error: error.message, attempts: error.attempts ?? [] }
      }
      setRuns((all) => [...all, { ...result, number: ++number.current, prompt, route, key }].slice(-40))
    }
    await Promise.all(Array.from({ length: count }, one))
    setBusy(false)
    refresh()
  }

  async function vote(good) {
    setVoted('Saving')
    try {
      await sendFeedback(latest.key, latest.id, good)
      setVoted('Saved. The next choice will use your vote.')
    } catch (error) {
      setVoted(error.message)
    }
    refresh()
  }

  const canVote = latest && !latest.error && status?.learn_routes.includes(latest.route)
  const hidden = Object.entries(latest?.masked ?? {}).map(([kind, n]) => `${n} ${kinds[kind] ?? kind}${n > 1 ? 's' : ''}`)

  return (
    <section id="live" className="live">
      <div className="intro">
        <h1>When an AI provider fails, your users should not notice.</h1>
        <p>
          LLM Gateway sits between an app and its AI providers. Set Alpha to “No answer”, send a request,
          and watch it still arrive.
        </p>
        <p className={status ? 'connection on' : 'connection'} role="status">
          {status ? 'Connected to the live gateway' : 'Waking up the free server. This can take a minute.'}
        </p>
      </div>

      <Junction runs={runs} status={status} providerModes={providerModes} onModeChange={changeMode} />

      <div className="desk">
        <form onSubmit={(e) => { e.preventDefault(); send(1) }}>
          <label htmlFor="prompt">Your request</label>
          <textarea id="prompt" value={prompt} maxLength={1000} required onChange={(e) => setPrompt(e.target.value)} />
          <div className="examples">
            <button type="button" onClick={() => setPrompt(examples.plain)}>Simple question</button>
            <button type="button" onClick={() => { setPrompt(examples.personal); setHideData(true) }}>With personal data</button>
          </div>
          <label htmlFor="route">Who chooses the provider?</label>
          <select id="route" value={route} onChange={(e) => setRoute(e.target.value)}>
            <option value="demo">Fixed order, Alpha first</option>
            <option value="demo-auto">The router learns from votes</option>
          </select>
          <label className="check"><input type="checkbox" checked={hideData} onChange={(e) => setHideData(e.target.checked)} /> Hide personal data from providers</label>
          <label className="check"><input type="checkbox" checked={useCache} onChange={(e) => setUseCache(e.target.checked)} /> Reuse the answer to a repeated question</label>
          <div className="actions">
            <button className="primary" disabled={busy || !status}>Send request</button>
            <button type="button" disabled={busy || !status} onClick={() => send(30)}>Send 30 at once</button>
          </div>
        </form>

        <div className="answer" aria-live="polite">
          <h2>Answer</h2>
          {!latest && <p className="quiet">Your answer will appear here.</p>}
          {latest?.error && <p className="problem">{latest.error}</p>}
          {latest?.text && <p>{latest.text}</p>}
          {hidden.length > 0 && <p className="hidden-data">The provider never saw {hidden.join(', ')}.</p>}
          {canVote && (
            <div className="vote">
              <button onClick={() => vote(true)} disabled={!!voted}>Good answer</button>
              <button onClick={() => vote(false)} disabled={!!voted}>Poor answer</button>
              <span role="status">{voted}</span>
            </div>
          )}
          <p className="quiet small">Demo providers are simulated, so answers only repeat your text. The routing is real.</p>
        </div>
      </div>

      <Board runs={runs} />

      {learned.length > 0 && <Learned rows={learned} />}
    </section>
  )
}

function Board({ runs }) {
  const rows = runs.slice(-6).reverse()
  return (
    <div className="board">
      <h2>Latest requests</h2>
      <table>
        <thead><tr><th>No.</th><th>Route taken</th><th>Time</th><th>Cost</th></tr></thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan="4">No requests yet</td></tr>}
          {rows.map((run) => (
            <tr key={run.number}>
              <td>{run.number}</td>
              <td>
                {run.attempts.length === 0 && (run.error ?? '')}
                {run.attempts.map((a, i) => (
                  <span key={i} className={a.outcome === 'ok' ? 'stop good' : 'stop'}>
                    {a.target === 'cache' ? 'Cache' : byTarget(a.target)?.title ?? a.target} {describe(a.outcome)}
                  </span>
                ))}
              </td>
              <td>{run.ms ? `${run.ms} ms` : 'Failed'}</td>
              <td>{run.cost === undefined ? 'None' : money(run.cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>Trains are slowed down so that you can follow them. Times on the board are real, from your browser and back.</p>
    </div>
  )
}

function Learned({ rows }) {
  return (
    <div className="learned">
      <h2>What the router has learned</h2>
      <p>It sends work to the cheapest provider that stays above 85% good answers, separately for each kind of task.</p>
      <table>
        <thead><tr><th>Team</th><th>Task</th><th>Provider</th><th>Good answers</th><th>Votes</th></tr></thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.team + row.route + row.kind + row.target}>
              <td>{row.team}</td>
              <td>{row.kind}</td>
              <td>{byTarget(row.target)?.title ?? row.target}</td>
              <td>{Math.round(row.good_share * 100)}%</td>
              <td>{Math.round(row.votes)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
