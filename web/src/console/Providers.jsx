import { useState } from 'react'
import { post, remove } from './api'
import useData from './useData'
import Loading from '../components/Loading'

export default function Providers() {
  const { data, reload } = useData('/providers')
  const [form, setForm] = useState({ kind: 'gemini', name: 'Gemini', key: '' })
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  if (!data) return <Loading>Loading your providers</Loading>
  const kind = data.kinds.find((k) => k.kind === form.kind)

  async function connect(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const made = await post('/providers', form)
      setMessage(`${made.name} is connected and offers ${made.models} models. Add it to a route to use it.`)
      setForm({ ...form, key: '' })
      reload()
    } catch (e) {
      setError(e.message)
    }
    setBusy(false)
  }

  async function disconnect(provider) {
    if (!window.confirm(`Remove ${provider.name} and its saved key?`)) return
    setError('')
    try {
      await remove(`/providers/${provider.id}`)
      reload()
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <>
      <h1>Providers</h1>
      <p className="lead">Connect the AI services you already use. Each key is tested, encrypted, and never shown again.</p>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="split">
        <div className="scroll">
          <table>
            <thead><tr><th>Name</th><th>Service</th><th>Key</th><th /></tr></thead>
            <tbody>
              {data.providers.map((p) => (
                <tr key={p.id}>
                  <td><strong>{p.name}</strong></td>
                  <td>{p.simulated ? 'Simulated' : data.kinds.find((k) => k.kind === p.kind)?.title}</td>
                  <td>{p.simulated ? 'Not needed' : `Ends in ${p.key_hint}`}</td>
                  <td>{!p.simulated && <button className="small-button" onClick={() => disconnect(p)}>Remove</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <form onSubmit={connect}>
          <h2>Connect a provider</h2>
          <label htmlFor="kind">Service</label>
          <select id="kind" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value, name: data.kinds.find((k) => k.kind === e.target.value).title.replace('Google ', '') })}>
            {data.kinds.map((k) => <option key={k.kind} value={k.kind}>{k.title}</option>)}
          </select>
          <label htmlFor="name">Name in this workspace</label>
          <input id="name" type="text" required maxLength={40} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <label htmlFor="key">API key</label>
          <input id="key" type="password" autoComplete="off" required minLength={8} value={form.key} onChange={(e) => setForm({ ...form, key: e.target.value })} />
          <p className="quiet small"><a href={kind.keys} target="_blank" rel="noreferrer">Get a {kind.title} key</a>. Use a separate key with a spending limit, so that you can cancel it at any time.</p>
          <button className="primary" disabled={busy}>{busy ? 'Testing the key' : 'Connect provider'}</button>
        </form>
      </div>
    </>
  )
}
