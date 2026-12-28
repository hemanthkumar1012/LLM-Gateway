import { useState } from 'react'
import { post, remove } from './api'
import Avatar from './Avatar'
import Contact from './Contact'
import { useWorkspace } from './Console'
import People, { roles } from './People'
import useData from './useData'
import Loading from '../components/Loading'

const photoOf = (m) => m.photo && `/api/members/${m.id}/photo?${m.photo}`

export default function Team() {
  const { workspace, isOwner } = useWorkspace()
  const { data, reload } = useData('/members', isOwner ? 15000 : 0)
  const [role, setRole] = useState('user')
  const [link, setLink] = useState('')
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')

  async function act(work) {
    setError('')
    try {
      await work()
    } catch (e) {
      setError(e.message)
    }
    await reload()
  }

  const invite = () => act(async () => {
    const { token } = await post('/invites', { role })
    // After the #, so that the token never reaches a server log.
    setLink(`${location.origin}/console/join#${token}`)
    setCopied(false)
  })

  if (!data) return <Loading>Loading your people</Loading>
  const { plan } = data
  const taken = data.members.length + data.invites.length
  const full = taken >= plan.people
  return (
    <>
      <h1>{isOwner ? 'Your people' : 'Team'}</h1>
      <p className="lead">{isOwner ? `You decide who is in ${workspace.name}, what each person may do, and how much they may spend.` : 'Everyone signs in with their own account, and the activity log shows who changed what.'}</p>
      {!workspace.email && <p className="notice">Adding people needs an account.</p>}

      {isOwner && workspace.email && (
        <>
          <div className="seats">
            <p><strong>{plan.name} plan</strong> <span>{taken} of {plan.people} places used{data.invites.length > 0 && ', open invitations included'}</span></p>
            {plan.id === 'free' && (data.asked_for_business
              ? <p className="success" role="status">You asked for the Business plan. The host of this site will get in touch.</p>
              : <button onClick={() => act(() => post('/members/ask-for-business'))}>Ask for Business, with 25 places</button>)}
          </div>
          <People members={data.members} base="/members" photoOf={photoOf} reload={reload} />

          <h2>Add someone</h2>
          <p>Choose what they may do and send them the link. They make their own account with it.</p>
          <div className="actions">
            <div className="choices" role="group" aria-label="Role">
              {roles.map(([v, t]) => <button key={v} aria-pressed={role === v} onClick={() => setRole(v)}>{t}</button>)}
            </div>
            <button className="primary" disabled={full} onClick={invite}>Create a link</button>
          </div>
          {full && <p className="quiet">All places are used. Remove somebody or cancel an invitation to add another person.</p>}
          {error && <p className="problem" role="alert">{error}</p>}
          {link && (
            <div className="new-key">
              <h2>Send this link to one person</h2>
              <p>It works once and for 7 days. It is shown only now.</p>
              <div className="copy"><code>{link}</code><button onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true))}>{copied ? 'Copied' : 'Copy'}</button></div>
            </div>
          )}
          {data.invites.length > 0 && (
            <ul className="events">
              {data.invites.map((i) => (
                <li key={i.id}><span>Open invitation as {i.role}, until {new Date(i.expires_at * 1000).toLocaleDateString()}</span><button className="link" onClick={() => act(() => remove(`/invites/${i.id}`))}>Cancel</button></li>
              ))}
            </ul>
          )}
        </>
      )}

      {!isOwner && (
        <div className="scroll">
          <table>
            <thead><tr><th>Person</th><th>Role</th></tr></thead>
            <tbody>
              {data.members.map((m) => (
                <tr key={m.id}>
                  <td>
                    <div className="member">
                      <Avatar src={photoOf(m)} name={m.details.name || m.email} />
                      <div>{m.details.name && <strong>{m.details.name}</strong>}<span>{m.email}{m.you && ' (you)'}</span><Contact details={m.details} /></div>
                    </div>
                  </td>
                  <td>{roles.find(([v]) => v === m.role)[1]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h2>What each role may do</h2>
      <dl className="facts-list">{roles.map(([v, t, text]) => <div key={v}><dt>{t}</dt><dd>{text}</dd></div>)}</dl>
      {isOwner && <p className="quiet small">The budget of a person covers the console and their own key. Editors can also create keys for apps on the Keys page, and those have budgets of their own.</p>}
    </>
  )
}
