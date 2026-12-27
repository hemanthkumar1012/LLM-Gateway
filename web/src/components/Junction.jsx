import { useGateway } from '../gateway'
import { lineState, providers } from '../providers'
import ConditionSelect from './ConditionSelect'
import TrackMap from './TrackMap'

export default function Junction({ runs, sent }) {
  const { status } = useGateway()
  const stops = providers.map((provider) => ({
    ...provider,
    breaker: status?.targets.find((t) => t.id === provider.target)?.breaker,
  }))
  return (
    <div className="junction">
      <TrackMap stops={stops} runs={runs} sent={sent} vertical />
      <ul className="terminals">
        {stops.map((stop) => (
          <li key={stop.name} style={{ '--line': stop.color }}>
            <strong>{stop.title}</strong>
            <span className="note">{stop.note}</span>
            <ConditionSelect provider={stop} />
            <span className={`state ${stop.breaker ?? ''}`}>{lineState[stop.breaker] ?? 'Connecting'}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
