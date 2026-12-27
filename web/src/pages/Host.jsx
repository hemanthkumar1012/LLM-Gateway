import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import StackedBars from '../charts/StackedBars'
import Loading from '../components/Loading'
import Avatar from '../console/Avatar'
import Contact from '../console/Contact'
import { ago, dollars } from '../console/format'
import { post, put, remove } from '../console/api'
import People from '../console/People'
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
export default function Host({ page = 'companies' }) {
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
  return <section className="page host-page">{page === 'account' ? <Customer key={id} id={id} /> : page === 'company' ? <Company key={id} id={id} /> : <Everyone page={page} />}</section>
}

const tabs = [['companies', '/host', 'Companies'], ['accounts', '/host/accounts', 'People']]

function Everyone({ page }) {
  const { data: numbers } = useData('/host/summary', 30000)
  return (
    <>
      <h1>Your customers</h1>
      <p className="lead">Every company and every person on LLM Gateway. Only you can open this page, and you can change everything here.</p>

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
            <div><dt>Companies that sent them</dt><dd>{count(numbers.workspaces_used_30d)}</dd></div>
            <div><dt>Their cost at list prices, simulated models included</dt><dd>{dollars(numbers.cost_30d_usd)}</dd></div>
          </dl>
          <StackedBars title="New accounts, last 30 days" buckets={numbers.days} series={joined} step={numbers.step} empty="Nobody new" />
        </>
      )}
      <nav className="choices host-tabs" aria-label="What to show">
        {tabs.map(([key, path, title]) => <Link key={key} className="tab" to={path} preventScrollReset aria-current={page === key ? 'page' : undefined}>{title}</Link>)}
      </nav>
      {page === 'accounts' ? <Accounts /> : <Companies />}
      <Mail />
    </>
  )
}

const mails = [['accounts', 'Somebody makes an account'], ['logins', 'Somebody signs in'], ['plans', 'A company asks for the Business plan']]

// Which e-mails the host wants, and a button to see whether they arrive.
function Mail() {
  const { data: mail, setData } = useData('/host/mail')
  const [said, setSaid] = useState(null)
  const [busy, setBusy] = useState(false)
  if (!mail) return null

  async function act(work) {
    setBusy(true)
    setSaid(null)
    try {
      await work()
    } catch (e) {
      setSaid(['problem', e.message])
    }
    setBusy(false)
  }
  const wants = Object.fromEntries(mails.map(([key]) => [key, mail[key]]))
  const choose = (next) => {
    setData({ ...mail, ...next }) // at once; if it cannot be saved, it goes back
    act(() => put('/host/mail', next).catch((e) => { setData(mail); throw e }))
  }

  return (
    <section className="delete-customer host-mail">
      <h2>E-mails to you</h2>
      {!mail.ready && <p className="notice">Not switched on yet. The server still needs the key of the mail service, RESEND_API_KEY.</p>}
      <p>{mail.ready ? <>Sent to <strong>{mail.to}</strong> when:</> : 'When it is on, you get a mail when:'}</p>
      {mails.map(([key, title]) => (
        <label key={key} className="check"><input type="checkbox" checked={mail[key]} disabled={busy} onChange={(e) => choose({ ...wants, [key]: e.target.checked })} /> {title}</label>
      ))}
      <div className="actions">
        <button type="button" disabled={busy || !mail.ready} onClick={() => act(async () => { const { to } = await post('/host/mail/test'); setSaid(['success', `Sent. Look in the inbox of ${to}, and in the spam folder too.`]) })}>Send me a test mail</button>
        {said && <span className={said[0]} role="status">{said[1]}</span>}
      </div>
      <p className="quiet small">Your own sign-ins are left out. Several sign-ins of one person within ten minutes make one mail, and there are at most 90 mails a day.</p>
    </section>
  )
}

// A list with a search and pages.
function useList(path) {
  const [typed, setTyped] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const { data: list, error } = useData(`${path}?page=${page}&search=${encodeURIComponent(search)}`, 30000)
  useEffect(() => {
    const timer = setTimeout(() => { setSearch(typed); setPage(0) }, 300)
    return () => clearTimeout(timer)
  }, [typed])
  const last = list ? Math.max(0, Math.ceil(list.total / list.page_size) - 1) : 0
  return {
    list, error, search,
    field: <input type="search" aria-label="Search by name or e-mail" placeholder="Name or e-mail" value={typed} onChange={(e) => setTyped(e.target.value)} />,
    pager: last > 0 && (
      <div className="actions">
        <button disabled={page === 0} onClick={() => setPage(page - 1)}>Newer</button>
        <span>Page {page + 1} of {last + 1}</span>
        <button disabled={page >= last} onClick={() => setPage(page + 1)}>Older</button>
      </div>
    ),
  }
}

const Waiting = ({ error, children }) => (error ? <p className="problem" role="alert">{error}</p> : <Loading small>{children}</Loading>)

function Companies() {
  const { list, error, search, field, pager } = useList('/host/companies')
  return (
    <>
      <div className="room-head"><h2>Companies</h2>{field}</div>
      {!list && <Waiting error={error}>Loading the companies</Waiting>}
      {list && (list.companies.length === 0 ? <p>{search ? 'No company matches this.' : 'There are no companies yet.'}</p> : (
        <div className="scroll">
          <table>
            <thead><tr><th>Company</th><th>Plan</th><th>People</th><th>Requests this month</th><th>Cost this month</th><th>Since</th></tr></thead>
            <tbody>
              {list.companies.map((c) => (
                <tr key={c.id}>
                  <td><Link to={`/host/company/${c.id}`}><strong>{c.name}</strong></Link><br /><span className="quiet">{c.owners.join(', ')}</span></td>
                  <td>{c.plan.name} {c.wants_business && <span className="kind host">Wants Business</span>} {c.paused && <span className="kind paused">Paused</span>}</td>
                  <td>{c.people} of {c.plan.people}</td>
                  <td>{count(c.requests)}</td>
                  <td>{dollars(c.cost_usd)}</td>
                  <td>{day(c.since)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {pager}
    </>
  )
}

function Company({ id }) {
  const navigate = useNavigate()
  const { data: c, error, reload } = useData(`/host/companies/${id}`, 15000)
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const back = <p><Link to="/host">All companies</Link></p>
  if (!c) return error ? <>{back}<p className="problem" role="alert">{error}</p></> : <Loading>Loading the company</Loading>
  const own = c.members.some((m) => m.host)

  async function change(body) {
    setBusy(true)
    setProblem('')
    try {
      await put(`/host/companies/${id}`, body)
    } catch (e) {
      setProblem(e.message)
    }
    await reload()
    setBusy(false)
  }

  return (
    <>
      {back}
      <h1>{c.name} {c.paused && <span className="kind paused">Paused</span>}</h1>
      <p className="lead">Owned by {c.owners.join(', ') || 'nobody'}. Here since {day(c.since)}, {count(c.requests)} requests this month.</p>
      {problem && <p className="problem" role="alert">{problem}</p>}

      <h2>Plan</h2>
      {c.wants_business && <p className="notice">The owner asked for the Business plan. Agree on the payment with them first, then switch it on here.</p>}
      <div className="actions">
        <div className="choices" role="group" aria-label="Plan">
          {c.plans.map((p) => <button key={p.id} disabled={busy} aria-pressed={c.plan.id === p.id} onClick={() => c.plan.id !== p.id && change({ plan: p.id })}>{p.name}, {p.people} people</button>)}
        </div>
        {!own && <button disabled={busy} onClick={() => (c.paused || window.confirm(`Pause ${c.name}? Everybody in it is signed out and all its keys stop.`)) && change({ paused: !c.paused })}>{c.paused ? 'Let the company work again' : 'Pause the company'}</button>}
      </div>
      {c.people > c.plan.people && <p className="quiet">It has more people than the plan allows. They stay, but nobody can be added.</p>}

      <h2>People</h2>
      <People members={c.members} base={`/host/companies/${id}/members`} photoOf={(m) => m.photo && `/api/host/customers/${m.person_id}/photo?${m.photo}`} reload={reload} />

      <h2>What happened</h2>
      <ul className="events">{c.events.map((e) => <li key={e.id}><span>{e.text}{e.who && `, by ${e.who}`}</span><time>{ago(e.created_at)}</time></li>)}</ul>

      {own ? <p className="quiet">You are in this company yourself, so it cannot be paused or deleted from here.</p> : (
        <Delete title="Delete this company" word={c.name} path={`/host/companies/${id}`} done={() => navigate('/host', { replace: true })}>
          This removes the company with its providers, keys, routes and history. The people keep their accounts. It cannot be undone.
        </Delete>
      )}
    </>
  )
}

function Accounts() {
  const { list, error, search, field, pager } = useList('/host/customers')
  return (
    <>
      <div className="room-head"><h2>People</h2>{field}</div>
      {!list && <Waiting error={error}>Loading the accounts</Waiting>}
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
                  <td><Kind customer={c} /> {c.paused && <span className="kind paused">Paused</span>}</td>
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
      {pager}
    </>
  )
}

function Customer({ id }) {
  const navigate = useNavigate()
  const { data: c, error, reload } = useData(`/host/customers/${id}`)
  const back = <p><Link to="/host/accounts">All people</Link></p>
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
                <td><Link to={`/host/company/${w.id}`}>{w.name}</Link></td>
                <td>{{ owner: 'Owner', editor: 'Editor', user: 'User', viewer: 'Viewer' }[w.role]}</td>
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

      {!c.host && (
        <>
          <Pause customer={c} reload={reload} />
          <Delete title="Delete this account" word={c.email} path={`/host/customers/${c.id}`} done={() => navigate('/host/accounts', { replace: true })}>
            This removes the person, their photo and details, and every workspace that only they are in, with its keys and history. They are signed out at once. In a shared workspace the others keep working, and if nobody else owns it, the longest member becomes the owner. It cannot be undone.
          </Delete>
        </>
      )}
    </>
  )
}

function Pause({ customer, reload }) {
  const [error, setError] = useState('')
  const change = () => {
    if (!customer.paused && !window.confirm(`Pause ${customer.email}? They are signed out everywhere and their keys stop.`)) return
    setError('')
    put(`/host/customers/${customer.id}`, { paused: !customer.paused }).catch((e) => setError(e.message)).finally(reload)
  }
  return (
    <section className="delete-customer">
      <h2>{customer.paused ? 'This account is paused' : 'Pause this account'}</h2>
      <p>{customer.paused ? 'The person cannot sign in, and their own keys are stopped. Nothing was deleted.' : 'The person cannot sign in any more and their own keys stop. Nothing is deleted, and you can let them in again.'}</p>
      <button type="button" onClick={change}>{customer.paused ? 'Let them in again' : 'Pause account'}</button>
      {error && <p className="problem" role="alert">{error}</p>}
    </section>
  )
}

function Delete({ title, word, path, done, children }) {
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function go(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await remove(path)
      done()
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <section className="delete-customer">
      <h2>{title}</h2>
      <p>{children}</p>
      {asking ? (
        <form className="second-form" onSubmit={go}>
          <label htmlFor="delete-word">Type {word} to confirm</label>
          <div>
            <input id="delete-word" type="text" autoComplete="off" autoCapitalize="none" spellCheck="false" value={typed} onChange={(e) => setTyped(e.target.value)} />
            <button className="danger" disabled={busy || typed.trim().toLowerCase() !== word.trim().toLowerCase()}>{busy ? 'Please wait' : 'Delete for good'}</button>
            <button type="button" className="link" disabled={busy} onClick={() => { setAsking(false); setTyped('') }}>Cancel</button>
          </div>
        </form>
      ) : <button type="button" className="danger" onClick={() => setAsking(true)}>{title}</button>}
      {error && <p className="problem" role="alert">{error}</p>}
    </section>
  )
}
