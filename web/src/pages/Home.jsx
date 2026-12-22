import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ask, demoKeys, sendFeedback } from '../api'
import Junction from '../components/Junction'
import Path from '../components/Path'
import Tour from '../components/Tour'
import { useGateway } from '../gateway'
import { money, titleOf } from '../providers'

const examples = {
  plain: 'Explain what a circuit breaker does, in two lines.',
  personal: 'Write to ravi@example.in. My Aadhaar is 2345 6789 0124 and my phone is +91 98765 43210.',
}
const kinds = { EMAIL: 'email', AADHAAR: 'Aadhaar number', PHONE: 'phone number', PAN: 'PAN', CARD: 'card number' }

export default function Home() {
  const { status, learned, hasGemini, refresh } = useGateway()
  const [prompt, setPrompt] = useState(examples.plain)
  const [route, setRoute] = useState('demo')
  const [hideData, setHideData] = useState(true)
  const [useCache, setUseCache] = useState(false)
  const [runs, setRuns] = useState([])
  const [waiting, setWaiting] = useState(0)
  const [voted, setVoted] = useState('')
  const number = useRef(0)
  const greeted = useRef(false)

  const gemini = route === 'smart'
  // The support and visitor teams have personal data masking switched on in the gateway's config.
  const key = gemini ? demoKeys.visitor : hideData ? demoKeys.support : demoKeys.search
  const latest = runs.at(-1)

  useEffect(() => {
    if (status && !greeted.current) {
      greeted.current = true
      send(1)
    }
  }, [status])

  async function send(count, options = { key, route, prompt, useCache }) {
    setWaiting((n) => n + count)
    setVoted('')
    const one = async () => {
      let result
      try {
        result = await ask(options)
      } catch (error) {
        result = { error: error.message, attempts: error.attempts ?? [] }
      }
      setRuns((all) => [...all, { ...result, ...options, number: ++number.current }].slice(-40))
      setWaiting((n) => n - 1)
    }
    await Promise.all(Array.from({ length: count }, one))
    refresh()
  }

  // The tour and the crowd always use the simulated providers.
  const sendSimulated = (count) => send(count, { key: demoKeys.search, route: 'demo', prompt, useCache: false, maxTokens: 200 })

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
    <section className="live">
      <div className="intro">
        <h1>When an AI provider fails, your users should not notice.</h1>
        <p>LLM Gateway sits between an app and its AI providers. Set Alpha to “No answer”, send a request, and watch it still arrive.</p>
        <p className={status ? 'connection on' : 'connection'} role="status">
          {status ? 'Connected to the live gateway' : 'Waking up the free server. This can take a minute.'}
        </p>
      </div>

      <Tour send={sendSimulated} />
      <Junction runs={runs} />

      <div className="desk">
        <form onSubmit={(e) => { e.preventDefault(); send(1) }}>
          <label htmlFor="prompt">Your request</label>
          <textarea id="prompt" value={prompt} maxLength={1000} required onChange={(e) => setPrompt(e.target.value)} />
          <div className="examples">
            <button type="button" onClick={() => setPrompt(examples.plain)}>Simple question</button>
            <button type="button" onClick={() => { setPrompt(examples.personal); setHideData(true) }}>With personal data</button>
          </div>
          <label htmlFor="route">Who answers?</label>
          <select id="route" value={route} onChange={(e) => setRoute(e.target.value)}>
            <option value="demo">Simulated providers, Alpha first</option>
            <option value="demo-auto">Simulated, the router learns from votes</option>
            <option value="smart" disabled={!hasGemini}>{hasGemini ? 'Real Gemini' : 'Real Gemini (not connected)'}</option>
          </select>
          <label className="check"><input type="checkbox" checked={hideData || gemini} disabled={gemini} onChange={(e) => setHideData(e.target.checked)} /> Hide personal data from providers</label>
          <label className="check"><input type="checkbox" checked={useCache} onChange={(e) => setUseCache(e.target.checked)} /> Reuse the answer to a repeated question</label>
          <div className="actions">
            <button className="primary" disabled={waiting > 0 || !status}>{waiting > 0 ? 'Waiting for the answer' : 'Send request'}</button>
            {!gemini && <button type="button" disabled={waiting > 0 || !status} onClick={() => sendSimulated(30)}>Send 30 at once</button>}
          </div>
        </form>

        <div className="answer" aria-live="polite">
          <h2>Answer</h2>
          {!latest && <p className="quiet">Your answer will appear here.</p>}
          {latest?.error && <p className="problem">{latest.error}</p>}
          {latest?.text && <p className="text">{latest.text}</p>}
          {hidden.length > 0 && <p className="hidden-data">The provider never saw {hidden.join(', ')}.</p>}
          {canVote && (
            <div className="vote">
              <button onClick={() => vote(true)} disabled={!!voted}>Good answer</button>
              <button onClick={() => vote(false)} disabled={!!voted}>Poor answer</button>
              <span role="status">{voted}</span>
            </div>
          )}
          <p className="quiet small">
            {gemini
              ? 'Real answers from Google Gemini. All visitors share a small limit, so please do not enter private details.'
              : 'Simulated providers only repeat your text. The routing is real.'}
          </p>
        </div>
      </div>

      <Board runs={runs} />
      {learned.length > 0 && <Learned rows={learned} />}

      <div className="invite">
        <h2>Now do it with your own providers</h2>
        <p>Open a workspace, connect Gemini, OpenAI, Anthropic, Groq, OpenRouter or DeepSeek, and draw your own route. Then point your app at it.</p>
        <Link className="button primary large" to="/console">Open a workspace</Link>
      </div>

      <div className="more">
        <Link to="/agent"><strong>Talk to the agent</strong> It checks orders and policies, and asks you before it gives a refund.</Link>
        <Link to="/monitor"><strong>Watch the numbers</strong> Send traffic, break a provider, and see what users would feel.</Link>
        <Link to="/results"><strong>Read the test results</strong> What each protection adds, measured under load.</Link>
      </div>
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
              <td>{run.attempts.length ? <Path stops={run.attempts} /> : run.error}</td>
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
              <td>{row.team}</td><td>{row.kind}</td><td>{titleOf(row.target)}</td>
              <td>{Math.round(row.good_share * 100)}%</td><td>{Math.round(row.votes)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
