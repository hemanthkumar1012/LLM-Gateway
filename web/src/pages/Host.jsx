import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import StackedBars from '../charts/StackedBars'
import Loading from '../components/Loading'
import Avatar from '../console/Avatar'
import Contact from '../console/Contact'
import { ago, dollars } from '../console/format'
import { remove } from '../console/api'
import useData from '../console/useData'
import { useSession } from '../session'

const day = (seconds) => new Date(seconds * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
const count = (n = 0) => n.toLocaleString()
const joined = [{ name: 'New accounts', color: 'var(--ink)', value: (d) => d.joined }]
const face = (c) => c.photo && `/api/host/customers/${c.id}/photo?${c.photo}`
const signsIn = (c) => [c.google ? 'Google' : 'Password', c.second_step && 'phone code'].filter(Boolean).join(' and ')
const nameOf = (c) => c.details.name || c.email.split('@')[0]
const Kind = ({ customer }) => <span className={customer.host ? 'kind host' : 'kind'}>{customer.host ? 'Host' : 'Customer'}</span>

// Only for the person who runs the site. The server checks this again for every number it sends.
export default function Host() {
  const { workspace } = useSession()
  const { id } = useParams()
  if (workspace === undefined) return <section className="page"><Loading>Opening the host page</Loading></section>
  if (!workspace?.host) {
    return (
      <section className="page">
        <h1>Only for the host</h1>
        <p className="lead">This page belongs to the person who runs the site. If that is you, sign in with your Google account. <Link to="/console">Open your console</Link></p>
      </section>
    )
  }
  return <section className="page host-page">{id ? <Customer key={id} id={id} /> : <Everyone />}</section>
}

function Everyone() {
  const { data: numbers } = useData('/host/summary', 30000)
  const [typed, setTyped] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const { data: list, error } = useData(`/host/customers?page=${page}&search=${encodeURIComponent(search)}`, 30000)

  useEffect(() => {
    const timer = setTimeout(() => { setSearch(typed); setPage(0) }, 300)
    return () => clearTimeout(timer)
  }, [typed])

  const last = list ? Math.max(0, Math.ceil(list.total / list.page_size) - 1) : 0
  return (
    <>
      <h1>Your customers</h1>
      <p className="lead">Everyone who has an account on LLM Gateway, and how much they use it. Only you can open this page.</p>

      {!numbers && <Loading small>Counting</Loading>}
      {numbers && (
        <>
          <dl className="figures">
            <div><dt>Accounts</dt><dd>{count(numbers.customers)}</dd></div>
            <div><dt>New in the last 7 days</dt><dd>{count(numbers.new_7d)}</dd></div>
            <div><dt>Used the site in the last 7 days</dt><dd>{count(numbers.active_7d)}</dd></div>
            <div><dt>Recruiter visits in the last 7 days</dt><dd>{count(numbers.recruiters_7d)}</dd></div>
          </dl>
          <dl className="figures">
            <div><dt>Requests in 30 days</dt><dd>{count(numbers.requests_30d)}</dd></div>
            <div><dt>Answered</dt><dd>{numbers.requests_30d ? `${((100 * numbers.answered_30d) / numbers.requests_30d).toFixed(1)}%` : 'None yet'}</dd></div>
            <div><dt>Workspaces that sent them</dt><dd>{count(numbers.workspaces_used_30d)}</dd></div>
            <div><dt>Their cost at list prices, simulated models included</dt><dd>{dollars(numbers.cost_30d_usd)}</dd></div>
          </dl>
          <StackedBars title="New accounts, last 30 days" buckets={numbers.days} series={joined} step={numbers.step} empty="Nobody new" />
        </>
      )}

      <div className="room-head">
        <h2>Accounts</h2>
        <input type="search" aria-label="Search by name or e-mail" placeholder="Name or e-mail" value={typed} onChange={(e) => setTyped(e.target.value)} />
      </div>
      {!list && (error ? <p className="problem" role="alert">{error}</p> : <Loading small>Loading the accounts</Loading>)}
      {list && (list.customers.length === 0 ? <p>{search ? 'Nobody matches this.' : 'Nobody has an account yet.'}</p> : (
        <div className="scroll">
          <table>
            <thead><tr><th>Account</th><th>Kind</th><th>Joined</th><th>Last seen</th><th>Signs in with</th><th>Requests, 30 days</th></tr></thead>
            <tbody>
              {list.customers.map((c) => (
                <tr key={c.id}>
                  <td>
                    <div className="member">
                      <Avatar src={face(c)} name={c.details.name || c.email} />
                      <div><Link to={`/host/${c.id}`}><strong>{nameOf(c)}</strong></Link><span>{c.email}</span></div>
                    </div>
                  </td>
                  <td><Kind customer={c} /></td>
                  <td>{day(c.since)}</td>
                  <td>{c.seen_at ? ago(c.seen_at) : 'Not recorded yet'}</td>
                  <td>{signsIn(c)}</td>
                  <td>{count(c.requests)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {last > 0 && (
        <div className="actions">
          <button disabled={page === 0} onClick={() => setPage(page - 1)}>Newer</button>
          <span>Page {page + 1} of {last + 1}</span>
          <button disabled={page >= last} onClick={() => setPage(page + 1)}>Older</button>
        </div>
      )}
    </>
  )
}

function Customer({ id }) {
  const { data: c, error } = useData(`/host/customers/${id}`)
  const back = <p><Link to="/host">All customers</Link></p>
  if (!c) return error ? <>{back}<p className="problem" role="alert">{error}</p></> : <Loading>Loading the account</Loading>
  return (
    <>
      {back}
      <div className="customer-head">
        <Avatar large src={face(c)} name={c.details.name || c.email} />
        <div>
          <h1>{nameOf(c)}</h1>
          <Kind customer={c} />
          <Contact details={c.details} email={c.email} />
          {c.details.about && <p className="words">{c.details.about}</p>}
        </div>
      </div>
      <dl className="facts-list">
        <div><dt>Joined</dt><dd>{day(c.since)}</dd></div>
        <div><dt>Last seen</dt><dd>{c.seen_at ? ago(c.seen_at) : 'Not recorded yet'}</dd></div>
        <div><dt>Signs in with</dt><dd>{signsIn(c)}</dd></div>
        <div><dt>Requests, 30 days</dt><dd>{count(c.requests)}, worth {dollars(c.cost_usd)} at list prices</dd></div>
      </dl>

      <h2>Workspaces</h2>
      <div className="scroll">
        <table>
          <thead><tr><th>Workspace</th><th>Role</th><th>Members</th><th>Own providers</th><th>Requests, 30 days</th><th>Answered</th><th>Last request</th></tr></thead>
          <tbody>
            {c.places.map((w) => (
              <tr key={w.id}>
                <td>{w.name}</td>
                <td>{{ owner: 'Owner', editor: 'Editor', viewer: 'Viewer' }[w.role]}</td>
                <td>{w.members}</td>
                <td>{w.providers.join(', ') || 'None, only simulated'}</td>
                <td>{count(w.requests)}</td>
                <td>{w.requests ? `${((100 * w.answered) / w.requests).toFixed(1)}%` : '–'}</td>
                <td>{w.last_request ? ago(w.last_request) : 'Never'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>What they did last</h2>
      {c.events.length === 0 && <p>Nothing in the activity log yet.</p>}
      <ul className="events">{c.events.map((e) => <li key={e.id}><span>{e.text}</span><time>{ago(e.created_at)}</time></li>)}</ul>

      {!c.host && <Delete customer={c} />}
    </>
  )
}

function Delete({ customer }) {
  const navigate = useNavigate()
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function go(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await remove(`/host/customers/${customer.id}`)
      navigate('/host', { replace: true })
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <section className="delete-customer">
      <h2>Delete this account</h2>
      <p>This removes the person, their photo and details, and every workspace that only they are in, with its keys and history. They are signed out at once. In a shared workspace the others keep working, and if nobody else owns it, the longest member becomes the owner. It cannot be undone.</p>
      {asking ? (
        <form className="second-form" onSubmit={go}>
          <label htmlFor="delete-email">Type {customer.email} to confirm</label>
          <div>
            <input id="delete-email" type="text" autoComplete="off" autoCapitalize="none" spellCheck="false" value={typed} onChange={(e) => setTyped(e.target.value)} />
            <button className="danger" disabled={busy || typed.trim().toLowerCase() !== customer.email}>{busy ? 'Please wait' : 'Delete for good'}</button>
            <button type="button" className="link" disabled={busy} onClick={() => { setAsking(false); setTyped('') }}>Cancel</button>
          </div>
        </form>
      ) : <button type="button" className="danger" onClick={() => setAsking(true)}>Delete account</button>}
      {error && <p className="problem" role="alert">{error}</p>}
    </section>
  )
}
