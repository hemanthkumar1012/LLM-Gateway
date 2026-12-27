import { useState } from 'react'
import { post, remove } from './api'
import { useWorkspace } from './Console'
import { ago } from './format'
import useData from './useData'
import Loading from '../components/Loading'

const rules = {
  line_closed: { title: 'A line is closed after failures' },
  failing: { title: 'Requests fail', unit: '% or more in 5 minutes', value: 5 },
  slow: { title: 'Answers are slow', unit: 'ms or more for the slowest 5%', value: 5000 },
  burn: { title: 'A route uses its error budget too fast' },
  budget: { title: 'A key nears its budget', unit: '% of the month used', value: 80 },
}
const services = {
  slack: ['Slack', 'https://hooks.slack.com/services/'],
  discord: ['Discord', 'https://discord.com/api/webhooks/'],
  google: ['Google Chat', 'https://chat.googleapis.com/v1/spaces/'],
}

export default function Alerts() {
  const { isOwner } = useWorkspace()
  const { data: alerts, reload } = useData('/alerts', 15000)
  const [form, setForm] = useState({ rule: 'line_closed', value: 0, service: 'slack', url: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function add(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await post('/alerts', { ...form, value: Number(form.value) })
      setForm({ ...form, url: '' })
      await reload()
    } catch (e) {
      setError(e.message)
    }
    setBusy(false)
  }

  if (!alerts) return <Loading>Loading your alerts</Loading>
  return (
    <>
      <h1>Alerts</h1>
      <p className="lead">A message in your team chat when something needs a person. You get one message when a line closes. Every other alert stays quiet for half an hour after a message.</p>
      <div className="split">
        <div>
          {!alerts.length && <p className="empty">No alerts yet.</p>}
          <ul className="events alerts">
            {alerts.map((a) => (
              <li key={a.id}>
                <span>
                  <strong>{rules[a.rule].title}</strong>{rules[a.rule].unit && `: ${a.value} ${rules[a.rule].unit}`}
                  <small className={a.problem ? 'bad-news' : 'quiet'}>To {services[a.service]?.[0] ?? a.service}. {a.problem ? `The last message did not arrive: ${a.problem}` : a.sent_at ? `Last message ${ago(a.sent_at)}` : 'No message yet'}</small>
                </span>
                {isOwner && <button className="small-button" onClick={() => remove(`/alerts/${a.id}`).then(reload, (e) => setError(e.message))}>Remove</button>}
              </li>
            ))}
          </ul>
        </div>
        {isOwner && (
          <form onSubmit={add}>
            <h2>Add an alert</h2>
            <label htmlFor="rule">Tell me when</label>
            <select id="rule" value={form.rule} onChange={(e) => setForm({ ...form, rule: e.target.value, value: rules[e.target.value].value ?? 0 })}>
              {Object.entries(rules).map(([v, r]) => <option key={v} value={v}>{r.title}</option>)}
            </select>
            {rules[form.rule].unit && <label className="with-unit"><input type="number" min="1" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} aria-label="Limit" /> {rules[form.rule].unit}</label>}
            <label htmlFor="service">Send it to</label>
            <select id="service" value={form.service} onChange={(e) => setForm({ ...form, service: e.target.value })}>
              {Object.entries(services).map(([v, [title]]) => <option key={v} value={v}>{title}</option>)}
            </select>
            <label htmlFor="url">Webhook address</label>
            <input id="url" type="url" required placeholder={services[form.service][1]} value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} />
            <p className="quiet small">A test message is sent at once. The address is stored encrypted and never shown again.</p>
            {error && <p className="problem" role="alert">{error}</p>}
            <button className="primary" disabled={busy}>{busy ? 'Sending a test message' : 'Add alert'}</button>
          </form>
        )}
      </div>
    </>
  )
}
