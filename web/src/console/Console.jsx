import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useOutletContext } from 'react-router'
import { get } from './api'
import Entrance from './Entrance'

const places = [
  ['/console', 'Overview'],
  ['/console/routes', 'Routes'],
  ['/console/providers', 'Providers'],
  ['/console/keys', 'Keys'],
  ['/console/playground', 'Playground'],
  ['/console/requests', 'Requests'],
  ['/console/settings', 'Settings'],
]

export const useWorkspace = () => useOutletContext()

export default function Console() {
  const [workspace, setWorkspace] = useState(undefined) // undefined = not known yet, null = signed out
  const [waking, setWaking] = useState(false)

  useEffect(() => {
    let timer
    const look = () =>
      get('/me').then(setWorkspace).catch((error) => {
        if (error.status === 401) return setWorkspace(null)
        setWaking(true)
        timer = setTimeout(look, 3000)
      })
    look()
    return () => clearTimeout(timer)
  }, [])

  if (workspace === undefined) {
    return <section className="page"><p role="status">{waking ? 'Waking up the free server. This can take a minute.' : 'Opening the console.'}</p></section>
  }
  if (!workspace) return <Entrance onOpen={setWorkspace} />

  return (
    <div className="console">
      <nav className="rail" aria-label="Console">
        <strong>{workspace.name}</strong>
        {places.map(([path, title]) => <NavLink key={path} to={path} end={path === '/console'}>{title}</NavLink>)}
      </nav>
      <div className="room">
        {!workspace.email && (
          <p className="notice">
            {workspace.temporary
              ? 'This server has no permanent database yet, so workspaces are lost when it restarts. Do not rely on them for real work.'
              : <>This workspace is tied to this browser and is removed after 7 quiet days. <Link to="/console/settings">Add an account to keep it</Link>.</>}
          </p>
        )}
        <Outlet context={{ workspace, setWorkspace }} />
      </div>
    </div>
  )
}
