import { describe, titleOf } from '../providers'
import Path from './Path'

// Like a railway timetable: one row for each line, and a bar from departure to arrival.
export default function Timetable({ request }) {
  const { attempts, ms } = request
  if (!attempts.length) return <p className="quiet">{request.target === 'cache' ? 'The saved answer was used, so no provider was asked.' : 'No provider was asked.'}</p>
  const end = Math.max(ms, 1, ...attempts.map((a) => a.at + a.ms))
  return (
    <figure className="timetable">
      <figcaption>When each line was asked, and when it finished</figcaption>
      {attempts.map((a, i) => (
        <div key={i}>
          <span>{titleOf(a.target)}</span>
          <div className="lane">
            {a.outcome === 'breaker_open' || a.outcome === 'busy'
              ? <em style={{ left: `${(100 * a.at) / end}%` }}>not asked, {describe(a.outcome)}</em>
              : <i className={a.outcome === 'ok' ? 'good' : ''} style={{ left: `${(100 * a.at) / end}%`, width: `${Math.max(1, (100 * a.ms) / end)}%` }} />}
          </div>
          <span className={a.outcome === 'ok' ? 'good' : ''}>{a.outcome === 'ok' ? 'answered' : describe(a.outcome)}{a.ms > 0 && `, ${a.ms} ms`}</span>
        </div>
      ))}
      <div className="scale"><span /><div><span>0 ms</span><span>{end} ms</span></div><span /></div>
      <p className="sr"><Path stops={attempts} /></p>
    </figure>
  )
}
