import { useEffect, useRef, useState } from 'react'
import { answerAgent, messageAgent } from '../api'
import Path, { parsePath } from '../components/Path'
import { useGateway } from '../gateway'

const steps = [['read', 'Read'], ['look_up', 'Look up'], ['write', 'Write'], ['check', 'Check'], ['approve', 'Approve'], ['send', 'Send']]
const titles = { ...Object.fromEntries(steps), hand_over: 'Hand over' }
const customers = [
  ['Late order', 'Order 1042 is still not here, and nobody answers the phone.'],
  ['Damaged item', 'My bottle from order 1077 arrived broken.'],
  ['No order number', 'Hello, I have a problem with my parcel.'],
]
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

export default function Agent() {
  const { status, hasGemini } = useGateway()
  const [route, setRoute] = useState('demo')
  const [breakAlpha, setBreakAlpha] = useState(true)
  const [draft, setDraft] = useState(customers[0][1])
  const [chat, setChat] = useState([])
  const [log, setLog] = useState([])
  const [current, setCurrent] = useState(null)
  const [request, setRequest] = useState(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const conversation = useRef(null)
  const abort = useRef(new AbortController())
  const end = useRef(null)

  useEffect(() => () => abort.current.abort(), [])
  useEffect(() => {
    if (chat.length > 1) end.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [chat, request])

  const simulated = route === 'demo'

  // Simulated steps finish in milliseconds, so they are shown one after another.
  async function follow(call) {
    const { signal } = abort.current
    let shown = Promise.resolve()
    const show = (event) => {
      shown = shown.then(async () => {
        if (signal.aborted) return
        await handle(event)
      })
    }
    setBusy(true)
    try {
      await call(signal, show)
    } catch (error) {
      if (!signal.aborted) show({ status: 'failed', text: error.message })
    }
    await shown
    if (signal.aborted) return
    setBusy(false)
  }

  async function handle(event) {
    if (event.status === 'conversation') {
      conversation.current = event.id
    } else if (event.status === 'started') {
      setCurrent(event.step)
      if (simulated) await pause(450)
    } else if (event.status === 'waiting') {
      setCurrent('approve')
      setRequest(event)
    } else if (event.status === 'done') {
      setCurrent(null)
    } else {
      setLog((all) => [...all, event])
      if (event.step === 'send') setChat((all) => [...all, { from: 'support', text: event.reply }])
      if (event.step === 'hand_over') setChat((all) => [...all, { from: 'note', text: 'Three drafts did not pass the check. A person should answer this one.' }])
      if (event.status === 'failed') {
        setCurrent(null)
        setChat((all) => [...all, { from: 'note', text: event.text }])
      }
      if (simulated) await pause(event.status === 'provider_broken' ? 800 : 400)
    }
  }

  function send(event) {
    event.preventDefault()
    const message = draft.trim()
    if (!message) return
    setChat((all) => [...all, { from: 'customer', text: message }])
    setDraft('')
    setLog([])
    follow((signal, show) =>
      messageAgent({ message, route, conversation: conversation.current, break_provider: simulated && breakAlpha }, signal, show))
  }

  function decide(approved) {
    setRequest(null)
    setChat((all) => [...all, { from: 'note', text: approved ? 'You approved the refund.' : 'You refused the refund.' }])
    setLog((all) => [...all, { step: 'approve', status: 'finished', text: approved ? 'Refund approved' : 'Refund refused' }])
    follow((signal, show) =>
      answerAgent({ conversation: conversation.current, approved, note, route }, signal, show))
    setNote('')
  }

  function restart(message = customers[0][1]) {
    abort.current.abort()
    abort.current = new AbortController()
    conversation.current = null
    setChat([])
    setLog([])
    setCurrent(null)
    setRequest(null)
    setBusy(false)
    setDraft(message)
  }

  const visited = new Set(log.map((item) => item.step))

  return (
    <section className="agent">
      <header>
        <div className="agent-intro">
          <h1>A support agent that asks before it pays</h1>
          <p>
            Write as the customer, then decide as the manager. The agent is built with LangGraph. It reads the message,
            looks up the order and the shop’s policies, writes a reply, checks it, and stops for your approval if money is involved.
          </p>
        </div>

        <ol className="loop" aria-label="Steps of the agent">
          {steps.map(([step, title]) => (
            <li key={step} className={current === step ? 'active' : visited.has(step) ? 'visited' : ''}>{title}</li>
          ))}
        </ol>
      </header>

      <div className="agent-desk">
        <div className="conversation">
          <div className="chat" aria-live="polite">
            {chat.length === 0 && (
              <div className="starters">
                <p>Choose a customer, or write your own message. Orders 1042, 1077 and 1090 exist.</p>
                {customers.map(([name, message]) => <button key={name} onClick={() => setDraft(message)}>{name}</button>)}
              </div>
            )}
            {chat.map((item, i) => <p key={i} className={`bubble ${item.from}`}>{item.text}</p>)}
            {request && (
              <div className="approval">
                <h2>Approve a refund of Rs {request.refund}?</h2>
                <p>Reason: {request.reason}. The agent is paused until you decide.</p>
                <blockquote>{request.draft}</blockquote>
                <label htmlFor="note">Note for the agent, if you refuse</label>
                <input id="note" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
                <div className="actions">
                  <button className="primary" onClick={() => decide(true)}>Approve refund</button>
                  <button onClick={() => decide(false)}>Refuse</button>
                </div>
              </div>
            )}
            <span ref={end} />
          </div>
          <form onSubmit={send}>
            <label htmlFor="message">Message from the customer</label>
            <textarea id="message" value={draft} maxLength={1000} disabled={busy || !!request} onChange={(e) => setDraft(e.target.value)} />
            <div className="actions">
              <button className="primary" disabled={busy || !!request || !status || !draft.trim()}>{busy ? 'Agent is working' : 'Send message'}</button>
              <button type="button" onClick={() => restart()} disabled={chat.length === 0}>New conversation</button>
            </div>
          </form>
        </div>

        <aside>
          <h2>What the agent did</h2>
          <ol className="log">
            {log.length === 0 && !busy && <li className="quiet">Steps appear here, with the provider that answered each one.</li>}
            {log.map((item, i) => <LogItem key={i} item={item} />)}
            {busy && <Working key={`${log.length} ${current}`} title={titles[current ?? 'read']} />}
          </ol>
          <div className="settings">
            <label htmlFor="model">Model</label>
            <select id="model" value={route} disabled={busy} onChange={(e) => { setRoute(e.target.value); restart(draft || customers[0][1]) }}>
              <option value="demo">Simulated, with prepared replies</option>
              <option value="smart" disabled={!hasGemini}>{hasGemini ? 'Real Gemini' : 'Real Gemini (not connected)'}</option>
            </select>
            {simulated && (
              <label className="check"><input type="checkbox" checked={breakAlpha} onChange={(e) => setBreakAlpha(e.target.checked)} /> Break the first model after the first step</label>
            )}
            <p className="quiet small">The shop, its orders and the refunds are examples. No money moves.</p>
          </div>
        </aside>
      </div>
    </section>
  )
}

// The step that runs now. A real model can take a while, so say what is going on.
function Working({ title }) {
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 4000)
    return () => clearTimeout(timer)
  }, [])
  return (
    <li className="working">
      <strong>{title}</strong> <i aria-hidden="true" /> Working
      {slow && <p>The model is slow right now. If it stays silent, the gateway asks another one.</p>}
    </li>
  )
}

function LogItem({ item }) {
  if (item.status === 'provider_broken') return <li className="broken">The first model stops answering</li>
  if (item.status === 'failed') return <li className="broken">{item.text}</li>
  return (
    <li>
      <strong>{titles[item.step]}</strong>{' '}
      {item.path && <Path stops={parsePath(item.path)} />}
      {item.step === 'look_up' && (
        <p>
          {item.order ? `Order ${item.order.id}: ${item.order.item}, ${item.order.status}. ` : 'No order number found. '}
          {item.refund > 0 && `The rule allows Rs ${item.refund}. `}
          {item.policies.length > 0 && `Policies: ${item.policies.join(', ')}.`}
        </p>
      )}
      {(item.step === 'check' || item.step === 'approve') && <p>{item.text}</p>}
    </li>
  )
}
