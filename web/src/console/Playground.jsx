import { useEffect, useRef, useState } from 'react'
import Path from '../components/Path'
import { post, stream } from './api'
import { money } from '../providers'
import useData from './useData'

const kinds = { EMAIL: 'e-mail', AADHAAR: 'Aadhaar number', PHONE: 'phone number', PAN: 'PAN', CARD: 'card number' }

export default function Playground() {
  const { data: routes } = useData('/routes')
  const [sides, setSides] = useState(['', ''])
  const [compare, setCompare] = useState(false)
  const [turns, setTurns] = useState([]) // [{ question, answers: [{ text, ... }] }]
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const abort = useRef(new AbortController())

  useEffect(() => () => abort.current.abort(), [])

  if (!routes) return <p role="status">Loading the playground.</p>
  if (!routes.length) return <p>Create a route first, then you can talk to it here.</p>

  const nameOf = (side) => sides[side] || routes[Math.min(side, routes.length - 1)].name
  const active = compare ? [0, 1] : [0]
  const canLearn = (name) => routes.find((r) => r.name === name)?.learn

  const update = (turn, side, change) =>
    setTurns((all) => all.map((t, i) => (i === turn ? { ...t, answers: t.answers.map((a, j) => (j === side ? { ...a, ...change } : a)) } : t)))

  async function send(event) {
    event.preventDefault()
    const question = draft.trim()
    if (!question) return
    const turn = turns.length
    setDraft('')
    setBusy(true)
    setTurns([...turns, { question, answers: [0, 1].map((side) => ({ route: nameOf(side), text: '', skipped: !active.includes(side) })) }])
    await Promise.all(active.map(async (side) => {
      // Each side remembers only its own answers.
      const messages = turns.filter((t) => t.answers[side].text && !t.answers[side].error).flatMap((t) => [
        { role: 'user', content: t.question }, { role: 'assistant', content: t.answers[side].text },
      ])
      try {
        const result = await stream({ model: nameOf(side), max_tokens: 1500, messages: [...messages, { role: 'user', content: question }] },
          (text) => update(turn, side, { text }), abort.current.signal)
        update(turn, side, { ...result, text: result.text || 'The model used its whole answer limit before writing anything.' })
      } catch (e) {
        if (e.name !== 'AbortError') update(turn, side, { error: e.message, attempts: e.attempts ?? [] })
      }
    }))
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
              {active.map((side) => <Answer key={side} answer={t.answers[side]} learns={canLearn(t.answers[side].route)} onVote={(good) => vote(i, side, good)} />)}
            </div>
          </div>
        ))}
      </div>
      <form onSubmit={send}>
        <label htmlFor="ask">Message</label>
        <textarea id="ask" value={draft} maxLength={8000} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !busy) send(e) }} />
        <button className="primary" disabled={busy || !draft.trim()}>{busy ? 'Waiting for the answer' : 'Send message'}</button>
      </form>
    </div>
  )
}

function Answer({ answer, learns, onVote }) {
  if (answer.skipped) return <div className="reply quiet">Not asked</div>
  const hidden = Object.entries(answer.masked ?? {}).map(([kind, n]) => `${n} ${kinds[kind]}`)
  return (
    <div className="reply">
      {answer.error ? <p className="problem">{answer.error}</p> : <p className="text">{answer.text || 'Thinking'}</p>}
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
