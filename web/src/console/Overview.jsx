import { useRef, useState } from 'react'
import { Link } from 'react-router'
import Lines from '../charts/Lines'
import StackedBars from '../charts/StackedBars'
import { lineColors, titleOf } from '../providers'
import RouteMap from './RouteMap'
import { ago, dollars } from './format'
import useData from './useData'
import useTraffic from './useTraffic'
import Loading from '../components/Loading'

const periods = [['15m', '15 minutes'], ['24h', '24 hours'], ['7d', '7 days'], ['30d', '30 days']]
const waits = [
  { key: 'p95_ms', name: 'Slowest 5% take at least', color: 'var(--late)' },
  { key: 'median_ms', name: 'Half are faster than', color: 'var(--ink)' },
]

export default function Overview() {
  const [period, setPeriod] = useState('15m')
  const { data: routes } = useData('/routes')
  const { data: connected } = useData('/providers')
  const { data: live, setData: setLive } = useData('/live', 3000)
  const { data: stats } = useData(`/stats?period=${period}`, period === '15m' ? 3000 : 30000)
  const { data: events } = useData('/events', 6000)
  const { data: engineer } = useData('/incidents', 6000)
  const [chosen, setChosen] = useState('')
  const [runs, setRuns] = useState([])
  const number = useRef(0)

  const route = routes?.find((r) => r.id === chosen) ?? routes?.[0]
  const { sent, left, start, stop } = useTraffic(route?.name, 2.5, (attempts) =>
    setRuns((all) => [...all, { number: ++number.current, attempts }].slice(-30)))

  if (!routes || !connected) return <Loading>Loading your workspace</Loading>

  // A line keeps its colour in the chart: the one it has on the first route that uses it.
  const colors = {}
  for (const r of routes) {
    const lines = lineColors(r.targets, connected.providers)
    r.targets.forEach((t, i) => {
      const provider = connected.providers.find((p) => p.id === t.provider_id)
      colors[`${provider?.name}/${t.model}`] ??= lines[i]
    })
  }
  const named = Object.keys(colors)
  const series = [
    ...named.map((target) => ({ name: titleOf(target), color: colors[target], value: (b) => b.answered[target] ?? 0 })),
    { name: 'Cache or old lines', color: 'var(--late)', value: (b) => Object.entries(b.answered).reduce((n, [t, c]) => n + (named.includes(t) ? 0 : c), 0) },
    { name: 'Failed or refused', color: 'var(--red)', value: (b) => b.failed + b.refused },
  ].filter((s) => named.length <= 4 || stats?.buckets.some(s.value))
  const simulatedOnly = route && [...route.targets, ...(route.release?.state === 'running' ? [route.release.target] : [])].every((t) => connected.providers.find((p) => p.id === t.provider_id)?.simulated)
  const totals = stats?.totals
  const incident = engineer?.incidents.find((i) => i.state === 'waiting' || i.state === 'working')

  return (
    <>
      <header className="room-head">
        <h1>Overview</h1>
        {routes.length > 1 && (
          <label>Route <select value={route.id} onChange={(e) => { stop(); setRuns([]); setChosen(e.target.value) }}>{routes.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
        )}
      </header>

      {incident && (
        <p className="notice">
          {incident.state === 'waiting' ? <><strong>{incident.title}.</strong> The AI engineer suggests a change and waits for your decision.</> : 'The AI engineer is looking into a problem.'} <Link to="/console/engineer">Open it</Link>
        </p>
      )}
      {!route && <p>This workspace has no routes. <Link to="/console/routes">Create a route</Link> to start.</p>}
      {route && (
        <div className="stage">
          <RouteMap route={route} providers={connected.providers} live={live} onLive={setLive} runs={runs} sent={sent} fast />
          <div className="actions">
            {left > 0
              ? <button onClick={stop}>Stop traffic ({left} s left)</button>
              : <button className="primary" onClick={start} disabled={!simulatedOnly}>Send traffic for a minute</button>}
            <span className="quiet">
              {simulatedOnly ? 'Then change the condition of a line and watch the requests find another way.' : 'Test traffic is only for routes with simulated providers, so that it cannot spend your money.'}
            </span>
          </div>
        </div>
      )}

      <div className="room-head">
        <h2>What your users feel</h2>
        <div className="choices" role="group" aria-label="Period">
          {periods.map(([value, title]) => <button key={value} aria-pressed={period === value} onClick={() => setPeriod(value)}>{title}</button>)}
        </div>
      </div>
      {!totals && <Loading small>Loading the numbers</Loading>}
      {totals && (
        <>
          <dl className="figures">
            <div><dt>Requests</dt><dd>{totals.requests}</dd></div>
            <div><dt>Answered</dt><dd>{totals.requests ? `${((100 * totals.answered) / totals.requests).toFixed(1)}%` : 'None yet'}</dd></div>
            <div><dt>Saved by a backup</dt><dd>{totals.rescued}</dd></div>
            <div><dt>Spent, and {dollars(totals.saved_usd)} less than always using the first line</dt><dd>{dollars(totals.spent_usd)}</dd></div>
          </dl>
          <div className="charts">
            <StackedBars title="Who answered" buckets={stats.buckets} series={series} step={stats.step} />
            <Lines title="How long users waited" buckets={stats.buckets} series={waits} step={stats.step} />
          </div>
        </>
      )}

      {live?.learned.length > 0 && (
        <>
          <h2>What the votes say</h2>
          <div className="scroll">
            <table>
              <thead><tr><th>Route</th><th>Kind of task</th><th>Line</th><th>Good answers</th><th>Votes</th></tr></thead>
              <tbody>{live.learned.map((v) => <tr key={v.route + v.kind + v.target}><td>{v.route}</td><td>{v.kind}</td><td>{titleOf(v.target)}</td><td>{Math.round(v.good_share * 100)}%</td><td>{Math.round(v.votes)}</td></tr>)}</tbody>
            </table>
          </div>
        </>
      )}

      <h2>What happened</h2>
      {!events && <Loading small>Loading the latest events</Loading>}
      <ul className="events">
        {events?.slice(0, 8).map((e) => <li key={e.id} className={e.kind}><span>{e.text}</span><time>{ago(e.created_at)}</time></li>)}
      </ul>
      <p className="after"><Link to="/console/activity">Everything that happened</Link></p>
    </>
  )
}
