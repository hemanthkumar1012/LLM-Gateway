import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import Tradeoff from '../charts/Tradeoff'
import { lineColors, titleOf } from '../providers'
import { post, put } from './api'
import { useWorkspace } from './Console'
import { dollars } from './format'
import useData from './useData'
import Loading from '../components/Loading'

const goals = [95, 99, 99.5, 99.9]
const percent = (v) => (v === 1 ? '100%' : `${(100 * v).toFixed(v > 0.9995 ? 2 : 1)}%`)

export default function Design() {
  const { mayEdit } = useWorkspace()
  const { data: routes, reload: reloadRoutes } = useData('/routes')
  const { data: connected } = useData('/providers')
  const [chosenRoute, setChosenRoute] = useState('')
  const [down, setDown] = useState([])
  const route = routes?.find((r) => r.id === chosenRoute) ?? routes?.[0]
  const query = down.map((id) => `down=${encodeURIComponent(id)}`).join('&')
  const { data, error: loadError, reload } = useData(route ? `/designs/${route.id}${query && `?${query}`}` : '/me')
  const [goal, setGoal] = useState(null)
  const [limit, setLimit] = useState(null)
  const [chosen, setChosen] = useState(null) // the key of a design
  const [busy, setBusy] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState('')

  useEffect(() => { setGoal(null); setLimit(null); setChosen(null) }, [route?.id])

  const good = goal ?? data?.good_pct ?? 99
  const slowest = data?.designs ? Math.ceil(Math.max(100, ...data.designs.map((d) => d.p95 ?? 0)) / 50) * 50 : 1000
  const wait = Math.min(limit ?? slowest, slowest)
  const designs = useMemo(() => (data?.designs ?? []).map((d) => ({
    ...d, id: `${d.order.join('-')}${d.hedge ? 'h' : ''}`, passes: 100 * d.good >= good - 1e-9 && d.p95 !== null && d.p95 <= wait,
  })), [data, good, wait])

  if (!routes || !connected) return <Loading>Loading the design studio</Loading>
  if (!route) return <><h1>Design studio</h1><p>Create a <Link to="/console/routes">route</Link> first.</p></>

  const colors = lineColors(route.targets, connected.providers)
  const current = designs[data?.current]
  // Among designs that meet the goal, the cheapest. If two cost the same, the faster one.
  const cheapest = designs.filter((d) => d.passes).sort((a, b) => a.usd_per_1000 - b.usd_per_1000 || a.p95 - b.p95)[0]
  // The route already does this if it only has more lines in reserve.
  const inUse = cheapest && current?.passes && current.hedge === cheapest.hedge && cheapest.order.every((line, i) => current.order[i] === line)
  const best = inUse ? current : cheapest
  const picked = designs.find((d) => d.id === chosen) ?? best ?? current
  const label = (d) => `${d.order.map((i) => titleOf(data.lines[i].id)).join(', then ')}${d.hedge ? ', racing' : ''}`
  const poor = data?.lines?.filter((l) => !l.enough) ?? []

  async function act(name, work) {
    setBusy(name)
    setError('')
    setNote('')
    try {
      setNote(await work())
    } catch (e) {
      setError(e.message)
    }
    setBusy('')
  }

  const measure = () => act('measure', async () => {
    const done = await post(`/designs/${route.id}/measure`)
    await reload()
    return `${done.calls} test calls sent for ${dollars(done.cost_usd)}. ${done.answered} were answered.`
  })

  const use = () => act('use', async () => {
    const { name, cache, learn } = route
    // Lines outside the design stay at the end as a reserve, so that using a design never removes a backup.
    const targets = [...picked.order, ...route.targets.keys().filter((i) => !picked.order.includes(i))].map((i) => route.targets[i])
    await put(`/routes/${route.id}`, { name, cache, learn, hedge: picked.hedge, targets })
    await reloadRoutes()
    setChosen(null)
    await reload()
    return `${name} now uses this design. Your other lines stay behind it as a reserve.`
  })

  return (
    <>
      <header className="room-head">
        <h1>Design studio</h1>
        {routes.length > 1 && <label>Route <select value={route.id} onChange={(e) => { setChosenRoute(e.target.value); setDown([]) }}>{routes.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label>}
      </header>
      <p className="lead">
        Every order of your lines, with and without racing, played on the calls from your own log. Choose what matters, and see what it costs.
      </p>
      {(error || loadError) && <p className="problem" role="alert">{error || loadError}</p>}
      {note && <p className="success" role="status">{note}</p>}

      {data?.lines && poor.length > 0 && (
        <div className="practice">
          <div>
            <strong>{data.designs.length ? `Little is known about ${poor.map((l) => titleOf(l.id)).join(' and ')}` : 'No calls have been recorded yet'}</strong>
            <p>A backup is seldom asked, so the log says little about it. Measuring sends 40 small requests to each line, {data.lines.length * 40} in total.</p>
          </div>
          {mayEdit && <button className="primary" disabled={!!busy} onClick={measure}>{busy === 'measure' ? 'Measuring' : 'Measure the lines'}</button>}
        </div>
      )}
      {!data && <Loading small>Trying every design on your traffic</Loading>}

      {designs.length > 0 && (
        <>
          <div className="goals">
            <div>
              <p className="field-title">Good requests, at least</p>
              <div className="choices" role="group" aria-label="Good requests, at least">
                {[...new Set([...goals, data.good_pct])].sort((a, b) => a - b).map((g) => <button key={g} aria-pressed={good === g} onClick={() => { setGoal(g); setChosen(null) }}>{g}%</button>)}
              </div>
              <p className="quiet small">Good means answered within {data.within_ms} ms. <Link to="/console/reliability">{data.has_objective ? 'Change the target' : 'Set your own target'}</Link></p>
            </div>
            <label>The slowest 5% wait at most {wait}&nbsp;ms
              <input type="range" min={50} max={slowest} step={10} value={wait} onChange={(e) => { setLimit(Number(e.target.value)); setChosen(null) }} />
            </label>
            <div>
              <p className="field-title">What if a provider is down?</p>
              <div className="choices" role="group" aria-label="Providers that are down">
                {data.lines.map((l) => <button key={l.id} aria-pressed={down.includes(l.id)} onClick={() => setDown(down.includes(l.id) ? down.filter((d) => d !== l.id) : [...down, l.id])}>{titleOf(l.id)}</button>)}
              </div>
            </div>
          </div>

          <div className="studio">
            <div>
              <Tradeoff designs={designs} limit={wait} current={current} best={best} chosen={picked} label={label} onChoose={(d) => setChosen(d.id)} />
              <ul className="legend">
                <li><i className="dot-key passes" />Meets the goal ({designs.filter((d) => d.passes).length})</li>
                <li><i className="dot-key misses" />Misses it ({designs.filter((d) => !d.passes).length})</li>
                <li><i className="dot-key edge" />Nothing is cheaper and faster than this line</li>
              </ul>
            </div>
            {picked && (
              <aside className="picked">
                {!best && <p className="bad-news">No design meets this goal. Allow more time, or add another provider.</p>}
                <h2>{picked === current ? (best === current ? 'What you have now is the best fit' : 'What you have now') : picked === best ? 'Best fit for this goal' : 'Your choice'}</h2>
                <ol className="chain">
                  {picked.order.map((i, n) => (
                    <li key={i} style={{ '--line': colors[i] }}>
                      <strong>{titleOf(data.lines[i].id)}</strong>
                      <span>{n === 0 ? 'is asked first' : n === 1 && picked.hedge ? 'joins the race if the first is slow' : 'answers if the others fail'}</span>
                    </li>
                  ))}
                </ol>
                <Compare now={current} then={picked} />
                {picked !== current && mayEdit && <button className="primary" disabled={!!busy || down.length > 0} onClick={use}>{busy === 'use' ? 'Saving' : 'Use this design'}</button>}
                {picked !== current && <p className="quiet small">These numbers say nothing about how good the answers are. <Link to="/console/replays">Compare the answers in a replay</Link> before you put a cheaper model first.</p>}
                {down.length > 0 && <p className="quiet small">Switch the imagined outage off to use a design.</p>}
              </aside>
            )}
          </div>

          <h2>What the numbers rest on</h2>
          <div className="scroll">
            <table>
              <thead><tr><th>Line</th><th>Answered</th><th>Failed</th><th>Half are faster than</th><th>1,000 answers cost</th></tr></thead>
              <tbody>
                {data.lines.map((l, i) => (
                  <tr key={l.id}>
                    <td><i className="dot-key" style={{ background: colors[i] }} />{titleOf(l.id)}{!l.enough && <span className="quiet"> (too few calls)</span>}</td>
                    <td>{l.answered}</td><td>{l.failed}</td><td>{l.median_ms === null ? 'Not known' : `${Math.round(l.median_ms)} ms`}</td><td>{dollars(l.usd_per_1000)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="quiet small after">
            {data.requests} requests of this route in the last 7 days, with {data.tokens[0]} tokens in and {data.tokens[1]} out on average.
            Compared with real runs in a load test, cost was off by up to 7% and the slowest 5% by up to 15%. <Link to="/results">See the test</Link>
          </p>
          <details className="all-designs">
            <summary>All {designs.length} designs as a table</summary>
            <div className="scroll">
              <table>
                <thead><tr><th>Design</th><th>Good</th><th>Slowest 5%</th><th>1,000 requests</th><th /></tr></thead>
                <tbody>
                  {[...designs].sort((a, b) => b.passes - a.passes || a.usd_per_1000 - b.usd_per_1000).map((d) => (
                    <tr key={d.id} className={d.passes ? '' : 'gone'}>
                      <td>{label(d)}</td><td>{percent(d.good)}</td><td>{d.p95 === null ? 'No answer' : `${Math.round(d.p95)} ms`}</td><td>{dollars(d.usd_per_1000)}</td>
                      <td><button className="small-button" onClick={() => { setChosen(d.id); window.scrollTo({ top: 0, behavior: 'smooth' }) }}>Look</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </>
  )
}

function Compare({ now, then }) {
  const rows = [
    ['Good requests', (d) => percent(d.good), (a, b) => b.good - a.good, 0.0005],
    ['Half are faster than', (d) => (d.p50 === null ? 'No answer' : `${Math.round(d.p50)} ms`), (a, b) => a.p50 - b.p50, 1],
    ['Slowest 5%', (d) => (d.p95 === null ? 'No answer' : `${Math.round(d.p95)} ms`), (a, b) => a.p95 - b.p95, 5],
    ['1,000 requests', (d) => dollars(d.usd_per_1000), (a, b) => a.usd_per_1000 - b.usd_per_1000, 1e-6],
  ]
  const same = !now || now === then
  return (
    <table className="compare-table">
      <thead><tr><th />{!same && <th>Now</th>}<th>{same ? 'Expected' : 'Then'}</th></tr></thead>
      <tbody>
        {rows.map(([title, show, gain, enough]) => {
          const change = same ? 0 : gain(now, then)
          return <tr key={title}><th scope="row">{title}</th>{!same && <td>{show(now)}</td>}<td className={change > enough ? 'gain' : change < -enough ? 'loss' : ''}>{show(then)}</td></tr>
        })}
      </tbody>
    </table>
  )
}
