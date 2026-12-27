import { useEffect, useRef } from 'react'
import { Link, NavLink, Outlet, useLocation, useOutletContext } from 'react-router'
import { useSession } from '../session'
import { post } from './api'
import Avatar from './Avatar'
import { icons } from '../components/icons'
import Loading from '../components/Loading'

export const groups = [
  ['Watch', [['/console', 'Overview'], ['/console/reliability', 'Reliability'], ['/console/requests', 'Requests'], ['/console/alerts', 'Alerts']]],
  ['Improve', [['/console/design', 'Design studio'], ['/console/engineer', 'AI engineer'], ['/console/replays', 'Replays'], ['/console/playground', 'Playground']]],
  ['Set up', [['/console/routes', 'Routes'], ['/console/providers', 'Providers'], ['/console/keys', 'Keys']]],
  ['Workspace', [['/console/account', 'Account'], ['/console/mine', 'Your usage'], ['/console/team', 'Your people'], ['/console/activity', 'Activity'], ['/console/settings', 'Settings']]],
]

// Users of a company have two pages: what they used, and the playground.
const forUsers = [['You', [['/console', 'Your usage'], ['/console/playground', 'Playground'], ['/console/account', 'Account']]]]
export function groupsFor(workspace) {
  const own = workspace?.role === 'user' ? forUsers : groups
  return workspace?.host ? [['Host', [['/host', 'Your customers']]], ...own] : own
}

export const useWorkspace = () => useOutletContext()

export default function Console() {
  const { workspace, setWorkspace, leave, waking, note } = useSession()
  const rail = useRef(null)
  const { pathname } = useLocation()
  const ready = Boolean(workspace)

  // The menu scrolls on its own, so bring the open page into view.
  useEffect(() => {
    const here = rail.current?.querySelector('.active')
    if (!here) return
    const [menu, item] = [rail.current.getBoundingClientRect(), here.getBoundingClientRect()]
    if (item.bottom > menu.bottom) rail.current.scrollTop += item.bottom - menu.bottom + 40
    if (item.top < menu.top) rail.current.scrollTop -= menu.top - item.top + 40
    if (item.right > menu.right) rail.current.scrollLeft += item.right - menu.right + 40
    if (item.left < menu.left) rail.current.scrollLeft -= menu.left - item.left + 40
  }, [pathname, ready])

  if (!workspace) {
    return <Loading>{waking ? 'Waking up the server' : 'Opening your console'}</Loading>
  }

  const allowed = workspace.role !== 'user' || forUsers[0][1].some(([path]) => path === pathname)
  return (
    <div className="console">
      <nav className="rail" ref={rail} aria-label="Console">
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
        {groupsFor(workspace).map(([name, places]) => (
          <div key={name} role="group" aria-label={name}>
            <span>{name}</span>
            {places.map(([path, title]) => {
              const Icon = icons[path]
              return <NavLink key={path} to={path} end={path === '/console'}><Icon aria-hidden="true" />{title}</NavLink>
            })}
          </div>
        ))}
      </nav>
      <div className="room">
        {workspace.recruiter && <p className="notice">You are looking around without an account. This workspace is only yours, so try anything. It is deleted after 7 quiet days. <Link to="/" onClick={leave}>Create an account</Link></p>}
        {note && <p className={note[0]} role="status">{note[1]}</p>}
        {workspace.role === 'viewer' && <p className="notice">You are a viewer here. You can look at everything, but changes are refused.</p>}
        {!allowed ? <><h1>Not for users</h1><p className="lead">This page is for the people who run the gateway of {workspace.name}. <Link to="/console">See your usage</Link></p></> : <Outlet key={workspace.id} context={{ workspace, setWorkspace, isOwner: workspace.role === 'owner', mayEdit: workspace.role !== 'viewer' }} />}
      </div>
    </div>
  )
}
