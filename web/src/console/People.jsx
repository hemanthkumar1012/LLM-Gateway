import { Fragment, useState } from 'react'
import { put, remove } from './api'
import Avatar from './Avatar'
import Contact from './Contact'
import { ago, dollars } from './format'

export const roles = [
  ['owner', 'Owner', 'Everything, also people, budgets, providers and alerts'],
  ['editor', 'Editor', 'Routes, app keys, trials, replays and the engineer'],
  ['user', 'User', 'Asks questions with a key and a budget of their own, and sees only their own use'],
  ['viewer', 'Viewer', 'Sees everything and changes nothing'],
]

// The people of one company, for its owner and for the host. `base` says where changes are sent.
export default function People({ members, base, photoOf, reload }) {
  const [editing, setEditing] = useState('') // whose limits are open
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function act(work) {
    setBusy(true)
    setError('')
    try {
      await work()
      setEditing('')
    } catch (e) {
      setError(e.message)
    }
    await reload()
    setBusy(false)
  }

  const change = (m, body) => act(() => put(`${base}/${m.id}`, body))
  const pause = (m) => (m.paused_at || window.confirm(`Pause ${m.email}? They are signed out and their key stops until you let them in again.`)) && change(m, { paused: !m.paused_at })
  const takeOut = (m) => window.confirm(`Remove ${m.email} from this company? Their key stops at once.`) && act(() => remove(`${base}/${m.id}`))

  return (
    <>
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="scroll">
        <table className="people">
          <thead><tr><th>Person</th><th>Role</th><th>Requests this month</th><th>Spent this month</th><th>Last request</th><th /></tr></thead>
          <tbody>
            {members.map((m) => (
              <Fragment key={m.id}>
                <tr>
                  <td>
                    <div className="member">
                      <Avatar src={photoOf(m)} name={m.details.name || m.email} />
                      <div>
                        {m.details.name && <strong>{m.details.name}</strong>}
                        <span>{m.email}{m.you && ' (you)'}</span>
                        {m.paused_at && <span className="kind paused">Paused</span>}
                        {m.host && <span className="kind host">Host</span>}
                        <Contact details={m.details} />
                      </div>
                    </div>
                  </td>
                  <td data-title="Role"><select aria-label={`Role of ${m.email}`} disabled={busy} value={m.role} onChange={(e) => change(m, { role: e.target.value })}>{roles.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></td>
                  <td data-title="Requests this month">{m.requests.toLocaleString()}</td>
                  <td data-title="Spent this month">
                    {dollars(m.spent_usd)} of ${m.budget_usd}
                    <span className="meter"><i style={{ width: `${Math.min(100, (100 * m.spent_usd) / m.budget_usd)}%` }} /></span>
                  </td>
                  <td data-title="Last request">{m.last_request ? ago(m.last_request) : 'None yet'}</td>
                  <td>
                    <div className="row-actions">
                      <button className="small-button" disabled={busy} aria-expanded={editing === m.id} onClick={() => setEditing(editing === m.id ? '' : m.id)}>Limits</button>
                      {!m.you && !m.host && <button className="small-button" disabled={busy} onClick={() => pause(m)}>{m.paused_at ? 'Let in again' : 'Pause'}</button>}
                      {!m.you && !m.host && <button className="small-button danger" disabled={busy} onClick={() => takeOut(m)}>Remove</button>}
                    </div>
                  </td>
                </tr>
                {editing === m.id && <tr><td colSpan="6"><Limits member={m} busy={busy} onSave={(body) => change(m, body)} onCancel={() => setEditing('')} /></td></tr>}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

function Limits({ member, busy, onSave, onCancel }) {
  const [form, setForm] = useState({ budget_usd: member.budget_usd, rpm: member.rpm })
  return (
    <form className="limits" onSubmit={(e) => { e.preventDefault(); onSave({ budget_usd: Number(form.budget_usd), rpm: Number(form.rpm) }) }}>
      <label>Budget a month, USD<input type="number" min="0.01" max="1000" step="any" required value={form.budget_usd} onChange={(e) => setForm({ ...form, budget_usd: e.target.value })} /></label>
      <label>Requests a minute<input type="number" min="1" max="600" required value={form.rpm} onChange={(e) => setForm({ ...form, rpm: e.target.value })} /></label>
      <button className="primary" disabled={busy}>Save limits</button>
      <button type="button" className="link" disabled={busy} onClick={onCancel}>Cancel</button>
    </form>
  )
}
