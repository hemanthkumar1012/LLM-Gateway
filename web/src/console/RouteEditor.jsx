import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import TrackMap from '../components/TrackMap'
import useWidth from '../useWidth'
import { lineColors } from '../providers'
import { put, remove } from './api'
import PickLine from './PickLine'
import Trial from './Trial'

const options = [
  ['hedge', 'Race a backup when the first line is late', 'If an answer takes longer than usual, the next line is asked too. The first answer wins. It costs up to 10% more calls.'],
  ['cache', 'Reuse the answer to a repeated question', 'Exactly the same request within 5 minutes gets the saved answer, at no cost.'],
  ['learn', 'Let votes choose the line', 'Send a vote after an answer. The cheapest line that stays above 85% good answers goes first, for each kind of task.'],
]
const TYPICAL = { input: 500, output: 250 }

const price = (t) => ((TYPICAL.input * t.input_per_m + TYPICAL.output * t.output_per_m) / 1e6) * 1000

export default function RouteEditor({ route, providers, onSaved }) {
  const navigate = useNavigate()
  const [box, width] = useWidth()
  const [form, setForm] = useState(route)
  const [dragged, setDragged] = useState(null)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const nameOf = (t) => providers.find((p) => p.id === t.provider_id)?.name ?? 'Removed provider'
  const colors = lineColors(form.targets, providers)
  const plain = ({ release, ...settings }) => JSON.stringify(settings)
  const changed = plain(form) !== plain(route)

  const setTargets = (targets) => { setMessage(''); setForm({ ...form, targets }) }
  const edit = (i, change) => setTargets(form.targets.map((t, j) => (i === j ? { ...t, ...change } : t)))
  function move(from, to) {
    if (to < 0 || to >= form.targets.length || from === to) return
    const targets = [...form.targets]
    targets.splice(to, 0, ...targets.splice(from, 1))
    setTargets(targets)
  }

  async function save(event) {
    event.preventDefault()
    setError('')
    try {
      const { id, release, ...body } = form
      const numbers = body.targets.map((t) => ({ ...t, input_per_m: Number(t.input_per_m), output_per_m: Number(t.output_per_m) }))
      await put(`/routes/${id}`, { ...body, targets: numbers })
      setForm({ ...form, targets: numbers })
      await onSaved()
      setMessage('Saved. New requests use it within 10 seconds.')
    } catch (e) {
      setError(e.message)
    }
  }

  async function destroy() {
    if (!window.confirm(`Delete the route ${route.name}? Apps that use it will get an error.`)) return
    try {
      await remove(`/routes/${route.id}`)
      await onSaved()
      navigate('/console/routes')
    } catch (e) {
      setError(e.message)
    }
  }

  const stops = form.targets.map((t, i) => ({ target: `${i} ${nameOf(t)}/${t.model}`, color: colors[i], breaker: 'closed' }))

  return (
    <form className="editor" onSubmit={save}>
      <p><Link to="/console/routes">All routes</Link></p>
      <header className="room-head">
        <label className="title-field">Route name
          <input type="text" value={form.name} pattern="[a-z0-9][a-z0-9\-]*" maxLength={40} required title="Small letters, numbers and hyphens" onChange={(e) => { setMessage(''); setForm({ ...form, name: e.target.value }) }} />
        </label>
        <div className="actions">
          <button className="primary" disabled={!changed}>Save route</button>
          <button type="button" onClick={destroy}>Delete route</button>
        </div>
      </header>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="problem" role="alert">{error}</p>}

      <h2>Lines, in the order they are tried</h2>
      <div className={width && width < 560 ? 'junction builder tall' : 'junction builder'} ref={box}>
        <TrackMap stops={stops} row={width && width < 560 ? 210 : 132} />
        <ol className="terminals">
          {form.targets.map((t, i) => (
            <li
              key={`${t.provider_id}/${t.model}`}
              style={{ '--line': colors[i] }}
              className={dragged === i ? 'dragged' : ''}
              draggable
              onDragStart={(e) => { setDragged(i); e.dataTransfer.effectAllowed = 'move' }}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => { e.preventDefault(); move(dragged, i); setDragged(null) }}
              onDragEnd={() => setDragged(null)}
            >
              <div className="line-name">
                <strong>{nameOf(t)}</strong>
                <span className="note">{t.model}</span>
              </div>
              <fieldset>
                <legend>Price for 1M tokens, in USD</legend>
                <label>In <input type="number" min="0" step="any" required value={t.input_per_m} onChange={(e) => edit(i, { input_per_m: e.target.value })} /></label>
                <label>Out <input type="number" min="0" step="any" required value={t.output_per_m} onChange={(e) => edit(i, { output_per_m: e.target.value })} /></label>
              </fieldset>
              <div className="line-actions">
                <button type="button" disabled={i === 0} aria-label={`Move ${nameOf(t)} up`} onClick={() => move(i, i - 1)}>Up</button>
                <button type="button" disabled={i === form.targets.length - 1} aria-label={`Move ${nameOf(t)} down`} onClick={() => move(i, i + 1)}>Down</button>
                <button type="button" disabled={form.targets.length === 1} aria-label={`Remove ${nameOf(t)}`} onClick={() => setTargets(form.targets.filter((_, j) => j !== i))}>Remove</button>
              </div>
            </li>
          ))}
        </ol>
      </div>

      {form.targets.length < 8 && <PickLine providers={providers} taken={form.targets} takenText="This model is already on the route." action="Add line" onPick={(t) => setTargets([...form.targets, t])} />}

      <h2>What happens if a line fails</h2>
      <WhatIf targets={form.targets} nameOf={nameOf} colors={colors} />

      <Trial route={route} providers={providers} changed={changed} onSaved={onSaved} />

      <h2>How this route behaves</h2>
      <div className="switches">
        {options.map(([key, title, text]) => (
          <label key={key}>
            <input type="checkbox" checked={form[key]} onChange={(e) => { setMessage(''); setForm({ ...form, [key]: e.target.checked }) }} />
            <span><strong>{title}</strong>{text}</span>
          </label>
        ))}
      </div>
    </form>
  )
}

function WhatIf({ targets, nameOf, colors }) {
  const normal = price(targets[0])
  return (
    <div className="scroll">
      <table>
        <thead><tr><th>Situation</th><th>Who answers</th><th>1,000 typical requests cost</th></tr></thead>
        <tbody>
          {targets.map((t, i) => {
            const cost = price(t)
            const failed = targets.slice(0, i).map(nameOf)
            const change = normal ? Math.round((100 * (cost - normal)) / normal) : 0
            return (
              <tr key={i}>
                <td>{i === 0 ? 'A normal day' : `${failed.join(' and ')} ${failed.length > 1 ? 'fail' : 'fails'}`}</td>
                <td><i className="dot-key" style={{ background: colors[i] }} />{nameOf(t)} {t.model}</td>
                <td>${cost.toFixed(3)}{i > 0 && change !== 0 && `, ${Math.abs(change)}% ${change < 0 ? 'less' : 'more'}`}</td>
              </tr>
            )
          })}
          <tr><td>All lines fail</td><td>Nobody. Your app gets a clear error.</td><td>$0</td></tr>
        </tbody>
      </table>
      <p className="quiet small">A typical request here is {TYPICAL.input} tokens in and {TYPICAL.output} tokens out.</p>
    </div>
  )
}
