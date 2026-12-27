import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useOutletContext } from 'react-router'
import { get, post } from './api'
import Avatar from './Avatar'
import Entrance from './Entrance'
import { readGoogleNote } from './google'

export const groups = [
  ['Watch', [['/console', 'Overview'], ['/console/reliability', 'Reliability'], ['/console/requests', 'Requests'], ['/console/alerts', 'Alerts']]],
  ['Improve', [['/console/design', 'Design studio'], ['/console/engineer', 'AI engineer'], ['/console/replays', 'Replays'], ['/console/playground', 'Playground']]],
  ['Set up', [['/console/routes', 'Routes'], ['/console/providers', 'Providers'], ['/console/keys', 'Keys']]],
  ['Workspace', [['/console/team', 'Team'], ['/console/activity', 'Activity'], ['/console/account', 'Account'], ['/console/settings', 'Settings']]],
]

export const useWorkspace = () => useOutletContext()

export default function Console() {
  const [workspace, setWorkspace] = useState(undefined) // undefined = not known yet, null = signed out
  const [note] = useState(readGoogleNote)
  const [waking, setWaking] = useState(false)
  // Without an account people see the sign-in page first, once in every visit.
  const [asked, setAsked] = useState(() => sessionStorage.getItem('without-account') === 'yes')

  useEffect(() => {
    if (note) history.replaceState(history.state, '', location.pathname) // a reload should not show it again
    let timer
    const look = () =>
      get('/me').then(setWorkspace).catch((error) => {
        if (error.status === 401) return setWorkspace(null)
        setWaking(true)
        timer = setTimeout(look, 3000)
      })
    look()
    return () => clearTimeout(timer)
  }, [note])

  if (workspace === undefined) {
    return <section className="page"><p role="status">{waking ? 'Waking up the free server. This can take a minute.' : 'Opening the console.'}</p></section>
  }
  if (!workspace || (!workspace.email && !asked)) {
    const enter = (opened) => {
      if (!opened.email) sessionStorage.setItem('without-account', 'yes')
      setAsked(true)
      setWorkspace(opened)
    }
    return <Entrance onOpen={enter} earlier={workspace} note={note} />
  }

  return (
    <div className="console">
      <nav className="rail" aria-label="Console">
        {workspace.workspaces.length > 1
          ? (
            <select aria-label="Workspace" value={workspace.id} onChange={(e) => post('/switch', { id: e.target.value }).then(setWorkspace)}>
              {workspace.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          )
          : <strong>{workspace.name}</strong>}
        {workspace.email && (
          <Link className="me" to="/console/account">
            <Avatar src={workspace.person.photo && `/api/account/photo?${workspace.person.photo}`} name={workspace.person.name || workspace.email} />
            <span className="who" title={workspace.email}>
              <b>{workspace.person.name || workspace.email.split('@')[0]}</b>
              <small>{workspace.email}</small>
            </span>
          </Link>
        )}
        {groups.map(([name, places]) => (
          <div key={name} role="group" aria-label={name}>
            <span>{name}</span>
            {places.map(([path, title]) => <NavLink key={path} to={path} end={path === '/console'}>{title}</NavLink>)}
          </div>
        ))}
      </nav>
      <div className="room">
        {note && <p className={note[0]} role="status">{note[1]}</p>}
        {!workspace.email && (
          <p className="notice">
            {workspace.temporary
              ? 'This server has no permanent database yet, so workspaces are lost when it restarts. Do not rely on them for real work.'
              : <>This workspace is tied to this browser and is removed after 7 quiet days. <Link to="/console/settings">Add an account to keep it</Link>.</>}
          </p>
        )}
        {workspace.role === 'viewer' && <p className="notice">You are a viewer here. You can look at everything, but changes are refused.</p>}
        <Outlet key={workspace.id} context={{ workspace, setWorkspace, isOwner: workspace.role === 'owner', mayEdit: workspace.role !== 'viewer' }} />
      </div>
    </div>
  )
}
