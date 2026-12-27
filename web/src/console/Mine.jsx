import { useState } from 'react'
import { titleOf } from '../providers'
import Loading from '../components/Loading'
import { post } from './api'
import { useWorkspace } from './Console'
import { clock, dollars, statusText } from './format'
import useData from './useData'

// What one person used in this company, and the key for their own apps.
export default function Mine() {
  const { workspace } = useWorkspace()
  if (!workspace.email) return <><h1>Your usage</h1><p className="lead">With an account you get your own key and budget.</p></>
  return <Page />
}

function Page() {
  const { data: mine, reload } = useData('/mine', 8000)
  const [secret, setSecret] = useState('')
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  if (!mine) return <Loading>Loading your usage</Loading>
  const left = Math.max(0, mine.budget_usd - mine.spent_usd)

  async function create() {
    if (mine.hint && !window.confirm('Make a new key? The old one stops working at once.')) return
    setError('')
    try {
      setSecret((await post('/mine/key')).key)
      setCopied(false)
      reload()
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <>
      <h1>Your usage</h1>
      <p className="lead">What you used in {mine.company} this month. The owner sets the limits.</p>
      <dl className="figures">
        <div><dt>Requests</dt><dd>{mine.requests.toLocaleString()}</dd></div>
        <div><dt>Answered</dt><dd>{mine.requests ? `${((100 * mine.answered) / mine.requests).toFixed(1)}%` : 'None yet'}</dd></div>
        <div><dt>Spent of ${mine.budget_usd}</dt><dd>{dollars(mine.spent_usd)}</dd></div>
        <div><dt>Left until the month ends</dt><dd>{dollars(left)}</dd></div>
      </dl>
      <p className="quiet">You may send {mine.rpm} requests a minute.</p>

      <h2>Your own key</h2>
      <p>Use it in your own apps. It shares the limits above with the playground.{mine.hint && <> Your key ends in <strong>{mine.hint}</strong>.</>}</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {secret && (
        <div className="new-key" role="status">
          <h2>Copy your key now</h2>
          <p>It is shown only this once.</p>
          <div className="copy"><code>{secret}</code><button onClick={() => navigator.clipboard.writeText(secret).then(() => setCopied(true))}>{copied ? 'Copied' : 'Copy key'}</button></div>
          <p className="quiet">Address for your app: <code>{location.origin}/v1</code></p>
        </div>
      )}
      <button className={mine.hint ? '' : 'primary'} onClick={create}>{mine.hint ? 'Make a new key' : 'Create my key'}</button>

      <h2>Your latest requests</h2>
      {mine.latest.length === 0 && <p>None yet. Ask something in the playground.</p>}
      {mine.latest.length > 0 && (
        <div className="scroll">
          <table>
            <thead><tr><th>Time</th><th>Route</th><th>Result</th><th>Answered by</th><th>Took</th><th>Cost</th></tr></thead>
            <tbody>{mine.latest.map((r) => <tr key={r.id}><td className="nowrap">{clock(r.at_ms)}</td><td>{r.route}</td><td>{statusText(r.status)}</td><td>{r.target ? titleOf(r.target) : '–'}</td><td>{r.ms} ms</td><td>{dollars(r.cost_usd)}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </>
  )
}
