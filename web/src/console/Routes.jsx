import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { lineColors } from '../providers'
import { get, post } from './api'
import RouteEditor from './RouteEditor'
import useData from './useData'
import Loading from '../components/Loading'

export default function Routes() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: routes, reload } = useData('/routes')
  const { data: connected } = useData('/providers')
  const [error, setError] = useState('')

  if (!routes || !connected) return <Loading>Loading your routes</Loading>
  const nameOf = (t) => connected.providers.find((p) => p.id === t.provider_id)?.name

  if (id) {
    const route = routes.find((r) => r.id === id)
    if (!route) return <p>This route does not exist any more. <Link to="/console/routes">See all routes</Link></p>
    return <RouteEditor key={route.release?.state === 'promoted' ? route.release.id : id} route={route} providers={connected.providers} onSaved={reload} />
  }

  async function create() {
    const names = routes.map((r) => r.name)
    let n = 2
    while (names.includes(`route-${n}`)) n += 1
    const alpha = connected.providers[0]
    try {
      const [first] = alpha.simulated ? await get(`/providers/${alpha.id}/models`) : [{ id: 'choose-a-model' }]
      const [input_per_m, output_per_m] = first.prices ?? [0, 0]
      const made = await post('/routes', { name: `route-${n}`, targets: [{ provider_id: alpha.id, model: first.id, input_per_m, output_per_m }] })
      await reload()
      navigate(`/console/routes/${made.id}`)
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <>
      <header className="room-head"><h1>Routes</h1><button className="primary" onClick={create}>Create a route</button></header>
      <p className="lead">Your app asks for a route by name, and the route decides which provider answers.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      <ul className="route-list">
        {routes.map((route) => (
          <li key={route.id}>
            <Link to={`/console/routes/${route.id}`}>
              <strong>{route.name}</strong>
              <span className="strip">{route.targets.map((t, i) => <i key={i} style={{ background: lineColors(route.targets, connected.providers)[i] }}>{nameOf(t)}</i>)}</span>
              <span className="quiet">{[route.release?.state === 'running' && 'trying a new model', route.hedge && 'races a backup', route.cache && 'reuses answers', route.learn && 'learns from votes'].filter(Boolean).join(', ') || 'plain order'}</span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  )
}
