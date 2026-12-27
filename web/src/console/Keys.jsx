import { useState } from 'react'
import { post, remove } from './api'
import { ago, dollars } from './format'
import useData from './useData'
import Loading from '../components/Loading'

const fresh = { name: '', rpm: 60, budget_usd: 5, days: '', mask: true, batch: false }

const samples = (key, route) => {
  const base = `${window.location.origin}/v1`
  return {
    Python: `from openai import OpenAI

client = OpenAI(
    base_url="${base}",
    api_key="${key}",
)
answer = client.chat.completions.create(
    model="${route}",
    messages=[{"role": "user", "content": "Hello"}],
)
print(answer.choices[0].message.content)`,
    JavaScript: `import OpenAI from 'openai'

const client = new OpenAI({
  baseURL: '${base}',
  apiKey: '${key}',
})
const answer = await client.chat.completions.create({
  model: '${route}',
  messages: [{ role: 'user', content: 'Hello' }],
})
console.log(answer.choices[0].message.content)`,
    curl: `curl ${base}/chat/completions \\
  -H "Authorization: Bearer ${key}" \\
  -H "Content-Type: application/json" \\
  -d '{"model": "${route}", "messages": [{"role": "user", "content": "Hello"}]}'`,
  }
}

export default function Keys() {
  const { data: keys, reload } = useData('/keys')
  const { data: routes } = useData('/routes')
  const [form, setForm] = useState(fresh)
  const [made, setMade] = useState(null) // the new key, until it is revoked or the page is left
  const [error, setError] = useState('')

  async function create(event) {
    event.preventDefault()
    setError('')
    try {
      const { key } = await post('/keys', { ...form, rpm: Number(form.rpm), budget_usd: Number(form.budget_usd), days: form.days ? Number(form.days) : null })
      setMade({ key, hint: key.slice(-4) })
      setForm(fresh)
      reload()
    } catch (e) {
      setError(e.message)
    }
  }

  async function revoke(key) {
    if (!window.confirm(`Revoke ${key.name}? Apps that use it stop working at once.`)) return
    await remove(`/keys/${key.id}`)
    if (key.hint === made?.hint) setMade(null)
    reload()
  }

  function state(key) {
    if (key.revoked_at) return 'Revoked'
    if (key.expires_at && key.expires_at < Date.now() / 1000) return 'Expired'
    return key.used_at ? `Used ${ago(key.used_at)}` : 'Not used yet'
  }

  return (
    <>
      <h1>Keys</h1>
      <p className="lead">Give each app its own key. If one leaks or spends too much, you stop only that one.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {made && (
        <div className="new-key" role="status">
          <h2>Copy your key now</h2>
          <p>It is shown only this once. We store a fingerprint of it, not the key.</p>
          <Copy text={made.key} />
        </div>
      )}
      <div className="split">
        <div className="scroll">
          <table>
            <thead><tr><th>Name</th><th>Spent this month</th><th>Requests</th><th>State</th><th /></tr></thead>
            <tbody>
              {keys?.length === 0 && <tr><td colSpan="5">No keys yet. Create one to connect your app.</td></tr>}
              {keys?.map((key) => (
                <tr key={key.id} className={key.revoked_at ? 'gone' : ''}>
                  <td><strong>{key.name}</strong><br /><span className="quiet small">ends in {key.hint}{key.mask && ', hides personal data'}{key.batch && ', background'}</span></td>
                  <td>
                    {dollars(key.spent)} of ${key.budget_usd}
                    <span className="meter"><i style={{ width: `${Math.min(100, (100 * key.spent) / key.budget_usd)}%` }} /></span>
                  </td>
                  <td>{key.requests}</td>
                  <td>{state(key)}</td>
                  <td>{!key.revoked_at && <button className="small-button" onClick={() => revoke(key)}>Revoke</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!keys && <Loading small>Loading your keys</Loading>}
        </div>
        <form onSubmit={create}>
          <h2>Create a key</h2>
          <label htmlFor="key-name">Which app is it for?</label>
          <input id="key-name" type="text" required maxLength={40} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <div className="pair">
            <label>Requests a minute<input type="number" min="1" max="600" required value={form.rpm} onChange={(e) => setForm({ ...form, rpm: e.target.value })} /></label>
            <label>Budget a month, USD<input type="number" min="0.01" max="1000" step="any" required value={form.budget_usd} onChange={(e) => setForm({ ...form, budget_usd: e.target.value })} /></label>
          </div>
          <label htmlFor="days">Ends after</label>
          <select id="days" value={form.days} onChange={(e) => setForm({ ...form, days: e.target.value })}>
            <option value="">Never</option><option value="7">7 days</option><option value="30">30 days</option><option value="90">90 days</option>
          </select>
          <label className="check"><input type="checkbox" checked={form.mask} onChange={(e) => setForm({ ...form, mask: e.target.checked })} /> Hide personal data from providers</label>
          <label className="check"><input type="checkbox" checked={form.batch} onChange={(e) => setForm({ ...form, batch: e.target.checked })} /> Background work, gives way to live users</label>
          <button className="primary">Create key</button>
        </form>
      </div>

      <h2>Connect your app</h2>
      <Samples samples={samples(made?.key ?? 'YOUR_KEY', routes?.[0]?.name ?? 'main')} />
    </>
  )
}

function Samples({ samples: all }) {
  const [language, setLanguage] = useState('Python')
  return (
    <div className="samples">
      <div className="choices" role="group" aria-label="Language">
        {Object.keys(all).map((name) => <button key={name} aria-pressed={language === name} onClick={() => setLanguage(name)}>{name}</button>)}
      </div>
      <pre><code>{all[language]}</code></pre>
      <Copy text={all[language]} hidden />
    </div>
  )
}

function Copy({ text, hidden }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    await navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
  return <div className="copy">{!hidden && <code>{text}</code>}<button onClick={copy}>{copied ? 'Copied' : hidden ? 'Copy code' : 'Copy key'}</button></div>
}
