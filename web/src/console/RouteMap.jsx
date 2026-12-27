import TrackMap from '../components/TrackMap'
import { lineColors, lineState } from '../providers'
import { put } from './api'

const conditions = [['ok', 'Working'], ['error', 'Down'], ['hang', 'No answer'], ['slow', 'Slow by 1.5 s'], ['ratelimit', 'Rate limited'], ['cut', 'Cuts off midway'], ['badjson', 'Writes broken JSON']]

// A route drawn as a map, with a switch on every simulated line.
export default function RouteMap({ route, providers, live, onLive, runs, sent, fast }) {
  const trial = route.release?.state === 'running' ? route.release : null
  const known = trial && route.targets.some((t) => t.provider_id === trial.target.provider_id && t.model === trial.target.model)
  const lines = trial && !known ? [...route.targets, trial.target] : route.targets
  const colors = lineColors(lines, providers)
  const stops = lines.map((t, i) => {
    const provider = providers.find((p) => p.id === t.provider_id)
    const target = `${provider?.name}/${t.model}`
    return { target, provider, model: t.model, color: colors[i], breaker: live?.lines[target]?.breaker, line: live?.lines[target] }
  })

  async function change(slot, mode) {
    onLive((now) => ({ ...now, lab: { ...now.lab, [slot]: mode } }))
    await put(`/lab/${slot}`, { mode })
  }

  return (
    <div className="junction route-map">
      <TrackMap key={route.id} stops={stops} runs={runs} sent={sent} row={112} fast={fast} />
      <ul className="terminals">
        {stops.map((stop) => (
          <li key={stop.target} style={{ '--line': stop.color }}>
            <strong>{stop.provider?.name}</strong>
            <span className="note">{stop.model}{trial?.target.model === stop.model && `, on trial with ${Math.round(100 * trial.share)}%`}</span>
            {stop.provider?.simulated && live && (
              <select aria-label={`Condition of ${stop.provider.name}`} value={live.lab[stop.provider.kind]} onChange={(e) => change(stop.provider.kind, e.target.value)}>
                {conditions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            )}
            <span className={`state ${stop.breaker ?? ''}`}>
              {lineState[stop.breaker] ?? 'Not used yet'}{stop.line?.in_use > 0 && `, ${stop.line.in_use} of ${stop.line.limit} busy`}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}
