import { useState } from 'react'
import { Link } from 'react-router'
import BudgetLine from '../charts/BudgetLine'
import { describe, titleOf } from '../providers'
import { put, remove } from './api'
import { useWorkspace } from './Console'
import useData from './useData'
import Loading from '../components/Loading'

const states = {
  ok: ['On target', 'fixed'], no_data: ['No requests yet', ''], used_up: ['Budget used up', 'undone'],
  fast: ['Failing fast', 'undone'], steady: ['Losing ground', 'waiting'],
}
const windows = [['5m', 'Last 5 minutes', 14.4], ['1h', 'Last hour', 14.4], ['30m', 'Last 30 minutes', 6], ['6h', 'Last 6 hours', 6]]
const number = (v) => v.toLocaleString(undefined, { maximumFractionDigits: v < 10 ? 1 : 0 })

export default function Reliability() {
  const { data, reload } = useData('/objectives', 4000)
  if (!data) return <Loading>Loading your reliability targets</Loading>
  return (
    <>
      <h1>Reliability</h1>
      <p className="lead">
        Say how many requests must be good. What is left over is your error budget: room for trials and changes. When it is used up, new trials are refused until the route is healthy again.
      </p>
      {!data.length && <p>Create a <Link to="/console/routes">route</Link> first.</p>}
      {data.map((r) => <RouteHealth key={r.route_id} item={r} onSaved={reload} />)}
    </>
  )
}

function RouteHealth({ item, onSaved }) {
  const { mayEdit } = useWorkspace()
  const [editing, setEditing] = useState(false)
  const { objective: goal, health: h } = item
  const [title, tone] = h ? states[h.state] : ['No target', '']
  const done = async () => { setEditing(false); await onSaved() }

  return (
    <section className="objective">
      <header>
        <div>
          <h2>{item.route}</h2>
          {goal && <p>{goal.good_pct}% of requests answered within {goal.within_ms} ms, over {goal.days} days. {mayEdit && !editing && <button className="link" onClick={() => setEditing(true)}>Change</button>}</p>}
        </div>
        <p className={`state-tag ${tone}`} role="status">{title}</p>
      </header>

      {(editing || !goal) && mayEdit && <Target item={item} onSaved={done} onCancel={goal && (() => setEditing(false))} />}

      {h && h.total > 0 && (
        <div className="budget">
          <div>
            <p className={h.used >= 1 ? 'left-over empty-budget' : 'left-over'}>{h.used >= 1 ? '0%' : `${Math.round(100 * (1 - h.used))}%`}</p>
            <p><strong>of the error budget is left.</strong> {number(h.bad)} of {number(h.total)} requests were bad, and {number(h.allowed)} were allowed.</p>
            <p className="quiet">{h.good_pct_now.toFixed(2)}% were good.</p>
          </div>
          <BudgetLine line={h.line} step={h.step} />
          <div>
            <h3>How fast it is used</h3>
            <p className="quiet small">At speed 1 the budget lasts exactly {goal.days} days. An alert needs both rows of a pair.</p>
            <dl className="speeds">
              {windows.map(([key, name, limit]) => (
                <div key={key} className={h.speed[key] >= limit ? 'over' : ''}>
                  <dt>{name}</dt>
                  <dd><span className="speed-bar"><i style={{ width: `${Math.min(100, (100 * h.speed[key]) / (limit * 1.5))}%` }} /><b /></span>{number(h.speed[key])} of {limit}</dd>
                </div>
              ))}
            </dl>
          </div>
          <div>
            <h3>Where it went</h3>
            {!item.causes.length && <p className="quiet">Nothing was lost.</p>}
            <ul className="causes">
              {item.causes.map((c) => (
                <li key={c.line + c.outcome}><span><strong>{titleOf(c.line)}</strong> {c.outcome === 'slow' ? 'answered too late' : c.outcome === 'all_failed' ? 'any more' : describe(c.outcome)}</span><b>{c.count}</b></li>
              ))}
            </ul>
            {item.causes.length > 0 && <p><Link to="/console/design">Look for a better design</Link></p>}
          </div>
        </div>
      )}
    </section>
  )
}

function Target({ item, onSaved, onCancel }) {
  const usual = Math.max(500, Math.ceil(((item.usual_ms ?? 1000) * 1.5) / 100) * 100)
  const [form, setForm] = useState(item.objective ?? { good_pct: 99, within_ms: usual, days: 28 })
  const [error, setError] = useState('')
  const set = (change) => setForm({ ...form, ...change })
  const bad = 1000 * (1 - form.good_pct / 100)

  async function save(event) {
    event.preventDefault()
    try {
      await put(`/objectives/${item.route_id}`, { good_pct: Number(form.good_pct), within_ms: Number(form.within_ms), days: Number(form.days) })
      await onSaved()
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <form className="target-form" onSubmit={save}>
      <label>Good requests <select value={form.good_pct} onChange={(e) => set({ good_pct: Number(e.target.value) })}>{[...new Set([90, 95, 99, 99.5, 99.9, form.good_pct])].sort((a, b) => a - b).map((v) => <option key={v} value={v}>{v}%</option>)}</select></label>
      <label>Answered within, in ms <input type="number" min="50" max="60000" value={form.within_ms} onChange={(e) => set({ within_ms: e.target.value })} /></label>
      <label>Over <select value={form.days} onChange={(e) => set({ days: Number(e.target.value) })}>{[1, 7, 28].map((v) => <option key={v} value={v}>{v === 1 ? '1 day' : `${v} days`}</option>)}</select></label>
      <button className="primary">{item.objective ? 'Save target' : 'Set target'}</button>
      {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
      {onCancel && <button type="button" onClick={() => remove(`/objectives/${item.route_id}`).then(onSaved, (e) => setError(e.message))}>Remove target</button>}
      <p className="quiet small">
        This allows {number(bad)} bad {bad === 1 ? 'request' : 'requests'} in 1,000.
        {item.usual_ms ? ` So far, 99% of the answers on this route came within ${item.usual_ms} ms.` : ''}
      </p>
      {error && <p className="problem" role="alert">{error}</p>}
    </form>
  )
}
