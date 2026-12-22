import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { getActivity } from '../api'
import TrainGraph from '../charts/TrainGraph'
import { useGateway } from '../gateway'

const TARGET = 99
const WINDOW_MS = 60000

// The promise and the reality, from the last five minutes of all visitors.
export default function ServiceLevel({ runs }) {
  const { status } = useGateway()
  const [data, setData] = useState(null)
  const [now, setNow] = useState(() => performance.now())
  const connected = Boolean(status)

  useEffect(() => {
    if (!connected) return
    let timer
    const loop = async () => {
      if (!document.hidden) {
        await getActivity().then(setData).catch(() => {})
        setNow(performance.now())
      }
      timer = setTimeout(loop, 5000)
    }
    loop()
    return () => clearTimeout(timer)
  }, [connected])

  const t = data?.totals
  const tried = t ? t.answered + t.failed : 0
  const share = tried ? (100 * t.answered) / tried : null
  const allowed = (tried * (100 - TARGET)) / 100
  const waits = data?.buckets.filter((b) => b.p95_ms != null) ?? []
  const right = Math.max(now, runs.at(-1)?.began ?? 0)
  const recent = runs.filter((r) => r.began > right - WINDOW_MS).map((r) => ({ ...r, attempts: r.stops, t: r.began - (right - WINDOW_MS) }))

  return (
    <section className="band service">
      <div className="service-head">
        <h2>The timetable is a promise</h2>
        <p>The promise: {TARGET}% of requests are answered, as long as one provider works. This is how it is kept right now, for all visitors of the last five minutes.</p>
        {share !== null && share < TARGET && <p className="service-missed">It is missed at the moment. That is normal after a visitor stops every provider, because then nobody can answer. The number recovers within five minutes.</p>}
      </div>
      <dl className="service-numbers">
        <div><dt>answered, with a target of {TARGET}%</dt><dd className={share !== null && share < TARGET ? 'bad' : ''}>{share === null ? 'No traffic' : `${Number(share.toFixed(1))}%`}</dd></div>
        <div><dt>lost, of {allowed < 1 ? 'less than one' : allowed.toFixed(1)} allowed</dt><dd>{t ? t.failed : 'Waiting'}</dd></div>
        <div><dt>saved by a second provider</dt><dd>{t ? t.rescued : 'Waiting'}</dd></div>
        <div><dt>is what the slowest 5% waited in the last busy moment</dt><dd>{waits.length ? `${waits.at(-1).p95_ms} ms` : 'Waiting'}</dd></div>
      </dl>
      <h3>Your trains of the last minute</h3>
      <TrainGraph runs={recent} span={WINDOW_MS} rightLabel="Now" />
      <p className="graph-note">Railways plan with this diagram. Time runs to the right, and every line is one of the trains above, from the gateway to the provider that answered.</p>
      <Link className="button primary" to="/live#drills">Run a failure drill</Link>
    </section>
  )
}
