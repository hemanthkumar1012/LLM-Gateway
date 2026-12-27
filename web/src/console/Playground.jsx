import { useEffect, useRef, useState } from 'react'
import Path from '../components/Path'
import { post, stream } from './api'
import { money } from '../providers'
import useData from './useData'
import Loading from '../components/Loading'

const SCHEMA = `{
  "type": "object",
  "properties": {
    "order_id": { "type": "string" },
    "urgent": { "type": "boolean" },
    "topic": { "enum": ["delivery", "refund", "other"] }
  },
  "required": ["order_id", "urgent", "topic"]
}`
const TOOL = {
  type: 'function',
  function: {
    name: 'get_order',
    description: 'Looks up one order in the shop',
    parameters: { type: 'object', properties: { order_id: { type: 'string' } }, required: ['order_id'] },
  },
}
const TOOL_RESULT = '{"order_id": "1042", "status": "on the way", "arrives": "tomorrow"}'
const shapes = [['text', 'Text'], ['json', 'JSON that fits a schema'], ['tool', 'Text, with a tool to use']]

const kinds = { EMAIL: 'e-mail', AADHAAR: 'Aadhaar number', PHONE: 'phone number', PAN: 'PAN', CARD: 'card number' }

export default function Playground() {
  const { data: routes } = useData('/routes')
  const [sides, setSides] = useState(['', ''])
  const [compare, setCompare] = useState(false)
  const [turns, setTurns] = useState([]) // [{ question, answers: [{ text, ... }] }]
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [shape, setShape] = useState('text')
  const [schema, setSchema] = useState(SCHEMA)
  const [problem, setProblem] = useState('')
  const abort = useRef(new AbortController())

  useEffect(() => () => abort.current.abort(), [])

  if (!routes) return <Loading>Loading the playground</Loading>
  if (!routes.length) return <p>Create a route first, then you can talk to it here.</p>

  const nameOf = (side) => sides[side] || routes[Math.min(side, routes.length - 1)].name
  const active = compare ? [0, 1] : [0]
  const canLearn = (name) => routes.find((r) => r.name === name)?.learn

  const update = (turn, side, change) =>
    setTurns((all) => all.map((t, i) => (i === turn ? { ...t, answers: t.answers.map((a, j) => (j === side ? { ...a, ...change } : a)) } : t)))

  function wanted() {
    if (shape === 'tool') return { tools: [TOOL] }
    if (shape === 'json') return { response_format: { type: 'json_schema', json_schema: { name: 'answer', schema: JSON.parse(schema) } } }
    return {}
  }

  // `history` is everything one side has said and heard so far, tool results included.
  async function ask(turn, side, history, extra) {
    try {
      const result = await stream({ model: nameOf(side), max_tokens: 1500, messages: history, ...extra },
        (text) => update(turn, side, { text }), abort.current.signal)
      const said = { role: 'assistant', content: result.text, ...(result.calls.length && { tool_calls: result.calls }) }
      update(turn, side, {
        ...result,
        text: result.text || (result.calls.length ? '' : 'The model used its whole answer limit before writing anything.'),
        history: [...history, said],
      })
    } catch (e) {
      if (e.name !== 'AbortError') update(turn, side, { error: e.message, attempts: e.attempts ?? [] })
    }
  }

  async function send(event) {
    event.preventDefault()
    const question = draft.trim()
    if (!question) return
    let extra
    try {
      extra = wanted()
    } catch {
      return setProblem('The schema is not valid JSON.')
    }
    setProblem('')
    const turn = turns.length
    setDraft('')
    setBusy(true)
    setTurns([...turns, { question, extra, answers: [0, 1].map((side) => ({ route: nameOf(side), text: '', skipped: !active.includes(side) })) }])
    await Promise.all(active.map((side) => {
      // Each side remembers only its own answers. A tool call that got no result is left out.
      const before = turns.map((t) => t.answers[side]).findLast((a) => a.history && !a.calls.length)?.history ?? []
      return ask(turn, side, [...before, { role: 'user', content: question }], extra)
    }))
    setBusy(false)
  }

  async function giveResults(turn, side, results) {
    const { calls, history } = turns[turn].answers[side]
    setBusy(true)
    update(turn, side, { text: '', calls: [], used: calls.map((c, i) => ({ ...c, result: results[i] })) })
    await ask(turn, side, [...history, ...calls.map((c, i) => ({ role: 'tool', tool_call_id: c.id, content: results[i] }))], turns[turn].extra)
    setBusy(false)
  }

  async function vote(turn, side, good) {
    update(turn, side, { vote: good ? 'Voted good' : 'Voted poor' })
    await post('/feedback', { id: turns[turn].answers[side].id, good }).catch((e) => update(turn, side, { vote: e.message }))
  }

  return (
    <div className="playground">
      <header className="room-head">
        <h1>Playground</h1>
        <div className="actions">
          <label className="check"><input type="checkbox" checked={compare} disabled={busy} onChange={(e) => setCompare(e.target.checked)} /> Compare two routes</label>
          <button onClick={() => setTurns([])} disabled={busy || !turns.length}>Start again</button>
        </div>
      </header>
      <div className={compare ? 'sides two' : 'sides'}>
        {active.map((side) => (
          <label key={side}>Route
            <select value={nameOf(side)} disabled={busy} onChange={(e) => setSides(sides.map((s, i) => (i === side ? e.target.value : s)))}>
              {routes.map((r) => <option key={r.id} value={r.name}>{r.name}</option>)}
            </select>
          </label>
        ))}
      </div>
      <div className="turns" aria-live="polite">
        {!turns.length && <p className="quiet">Ask something. You will see which line answered, how long it took and what it cost.</p>}
        {turns.map((t, i) => (
          <div key={i}>
            <p className="bubble customer">{t.question}</p>
            <div className={compare ? 'sides two' : 'sides'}>
              {active.map((side) => <Answer key={side} answer={t.answers[side]} learns={canLearn(t.answers[side].route)} busy={busy} onResults={(results) => giveResults(i, side, results)} onVote={(good) => vote(i, side, good)} />)}
            </div>
          </div>
        ))}
      </div>
      <form onSubmit={send}>
        <div className="shape">
          <label>The answer should be
            <select value={shape} disabled={busy} onChange={(e) => setShape(e.target.value)}>
              {shapes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {shape === 'json' && (
            <label>Schema
              <textarea className="code" rows={10} value={schema} spellCheck={false} onChange={(e) => setSchema(e.target.value)} />
            </label>
          )}
          {shape === 'json' && <p className="quiet small">The gateway checks every answer. If it does not fit, the next line is asked.</p>}
          {shape === 'tool' && <p className="quiet small">The model can ask for <code>get_order</code>. You play the shop and send the result back. Try: Where is my order 1042?</p>}
          {problem && <p className="problem" role="alert">{problem}</p>}
        </div>
        <label htmlFor="ask">Message</label>
        <textarea id="ask" value={draft} maxLength={8000} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !busy) send(e) }} />
        <button className="primary" disabled={busy || !draft.trim()}>{busy ? 'Waiting for the answer' : 'Send message'}</button>
      </form>
    </div>
  )
}

function Answer({ answer, learns, busy, onResults, onVote }) {
  if (answer.skipped) return <div className="reply quiet">Not asked</div>
  const hidden = Object.entries(answer.masked ?? {}).map(([kind, n]) => `${n} ${kinds[kind]}`)
  return (
    <div className="reply">
      {answer.error ? <p className="problem">{answer.error}</p> : (
        <>
          {answer.used?.map((c) => <p key={c.id} className="call used"><code>{c.function.name}({c.function.arguments})</code> returned <code>{c.result}</code></p>)}
          {answer.calls?.length > 0
            ? <ToolCalls calls={answer.calls} busy={busy} onResults={onResults} />
            : isJson(answer) ? <pre className="json">{JSON.stringify(JSON.parse(answer.text), null, 2)}</pre> : <p className="text">{answer.text || 'Thinking'}</p>}
        </>
      )}
      {answer.attempts?.length > 0 && <p className="facts"><Path stops={answer.attempts} /></p>}
      {answer.ms && (
        <p className="facts quiet">
          First word after {answer.firstMs} ms, all of it after {answer.ms} ms, {answer.tokens} tokens, {money(answer.cost_usd ?? 0)}
        </p>
      )}
      {hidden.length > 0 && <p className="facts hidden-data">The provider never saw {hidden.join(', ')}.</p>}
      {learns && answer.ms && (
        <div className="vote">
          {answer.vote ? <span role="status">{answer.vote}</span> : <><button className="small-button" onClick={() => onVote(true)}>Good answer</button><button className="small-button" onClick={() => onVote(false)}>Poor answer</button></>}
        </div>
      )}
    </div>
  )
}

function isJson(answer) {
  if (!answer.ms || !answer.text.startsWith('{')) return false
  try {
    JSON.parse(answer.text)
    return true
  } catch {
    return false
  }
}

function ToolCalls({ calls, busy, onResults }) {
  const [results, setResults] = useState(calls.map(() => TOOL_RESULT))
  return (
    <div className="call">
      {calls.map((c, i) => (
        <label key={c.id}>The model wants to use <code>{c.function.name}({c.function.arguments})</code>
          <textarea className="code" rows={2} value={results[i]} onChange={(e) => setResults(results.map((r, j) => (j === i ? e.target.value : r)))} />
        </label>
      ))}
      <button className="small-button" disabled={busy} onClick={() => onResults(results)}>Send the result</button>
    </div>
  )
}
