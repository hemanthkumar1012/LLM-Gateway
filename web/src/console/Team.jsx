import { useState } from 'react'
import { Link } from 'react-router'
import { post, put, remove } from './api'
import Avatar from './Avatar'
import Contact from './Contact'
import { useWorkspace } from './Console'
import useData from './useData'
import Loading from '../components/Loading'

const roles = [
  ['owner', 'Owner', 'Everything, also members, providers and alerts'],
  ['editor', 'Editor', 'Routes, keys, trials, replays and the engineer'],
  ['viewer', 'Viewer', 'Sees everything and changes nothing'],
]

export default function Team() {
  const { workspace, isOwner } = useWorkspace()
  const { data, reload } = useData('/members')
  const [role, setRole] = useState('editor')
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

  if (!data) return <Loading>Loading your team</Loading>
  return (
    <>
      <h1>Team</h1>
      <p className="lead">Everyone signs in with their own account, and the activity log shows who changed what.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {!workspace.email && <p className="notice">First <Link to="/console/settings">add an account to this workspace</Link>. Then you can invite others.</p>}

      {data.members.length > 0 && (
        <div className="scroll">
          <table>
            <thead><tr><th>Member</th><th>Role</th>{isOwner && <th />}</tr></thead>
            <tbody>
              {data.members.map((m) => (
                <tr key={m.id}>
                  <td>
                    <div className="member">
                      <Avatar src={m.photo && `/api/members/${m.id}/photo?${m.photo}`} name={m.details.name || m.email} />
                      <div>
                        {m.details.name && <strong>{m.details.name}</strong>}
                        <span>{m.email}{m.you && ' (you)'}</span>
                        <Contact details={m.details} />
                      </div>
                    </div>
                  </td>
                  <td>
                    {isOwner
                      ? <select aria-label={`Role of ${m.email}`} value={m.role} onChange={(e) => act(() => put(`/members/${m.id}`, { role: e.target.value }))}>{roles.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
                      : roles.find(([v]) => v === m.role)[1]}
                  </td>
                  {isOwner && <td>{!m.you && <button className="small-button" onClick={() => window.confirm(`Remove ${m.email} from this workspace?`) && act(() => remove(`/members/${m.id}`))}>Remove</button>}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {isOwner && workspace.email && (
        <>
          <h2>Invite someone</h2>
          <div className="actions">
            <div className="choices" role="group" aria-label="Role">
              {roles.map(([v, t]) => <button key={v} aria-pressed={role === v} onClick={() => setRole(v)}>{t}</button>)}
            </div>
            <button className="primary" onClick={invite}>Create a link</button>
          </div>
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

      <h2>What each role may do</h2>
      <dl className="facts-list">{roles.map(([v, t, text]) => <div key={v}><dt>{t}</dt><dd>{text}</dd></div>)}</dl>
    </>
  )
}
