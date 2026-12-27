import { useEffect, useRef, useState } from 'react'
import { ask, demoKeys, getActivity } from '../api'
import Lines from '../charts/Lines'
import StackedBars from '../charts/StackedBars'
import { timeLabel } from '../charts/scale'
import ConditionSelect from '../components/ConditionSelect'
import { useGateway } from '../gateway'
import { providers, titleOf } from '../providers'
import Loading from '../components/Loading'

const TRAFFIC_SECONDS = 40
const EVERY_MS = 250
const dollars = (usd) => `$${usd.toFixed(4)}`
const known = providers.map((p) => p.target)
const others = (bucket) => Object.entries(bucket.answered).reduce((sum, [target, n]) => (known.includes(target) ? sum : sum + n), 0)

const answeredBy = [
  ...providers.map((p) => ({ name: p.title, color: p.color, value: (b) => b.answered[p.target] ?? 0 })),
  { name: 'Cache or Gemini', color: 'var(--late)', value: others },
  { name: 'Failed or refused', color: 'var(--red)', value: (b) => b.failed + b.refused },
]
const times = [
  { key: 'p95_ms', name: 'Slowest 5% take at least', color: 'var(--late)' },
  { key: 'median_ms', name: 'Half are faster than', color: 'var(--ink)' },
]

export default function Monitor() {
  const { status } = useGateway()
  const [data, setData] = useState(null)
  const [left, setLeft] = useState(0)
  const timer = useRef(null)

  useEffect(() => {
    if (!status) return
    let next
    const loop = async () => {
      if (!document.hidden) await getActivity().then(setData).catch(() => {})
      next = setTimeout(loop, 3000)
    }
    loop()
    return () => clearTimeout(next)
  }, [Boolean(status)])

  useEffect(() => () => clearInterval(timer.current), [])

  function start() {
    let sent = 0
    setLeft(TRAFFIC_SECONDS)
    timer.current = setInterval(() => {
      ask({ key: demoKeys.search, route: 'demo', prompt: 'Is my order on the way?', maxTokens: 100 }).catch(() => {})
      sent += 1
      const remaining = TRAFFIC_SECONDS - Math.floor((sent * EVERY_MS) / 1000)
      setLeft(remaining)
      if (remaining <= 0) stop()
    }, EVERY_MS)
  }

  function stop() {
    clearInterval(timer.current)
    setLeft(0)
  }

  const totals = data?.totals
  const share = totals?.requests ? `${((100 * totals.answered) / totals.requests).toFixed(1)}%` : 'None yet'

  return (
    <div className="monitor">
      <section>
        <h1>What users feel, live</h1>
        <p className="lead">
          Start the traffic, then set the first model to “No answer”. The bars change shade, but the requests keep being answered.
          This page shows the last 5 minutes, from all visitors. The three models are simulated.
        </p>

        <div className="controls">
          {left > 0
            ? <button onClick={stop}>Stop traffic ({left} s left)</button>
            : <button className="primary" onClick={start} disabled={!status}>Send 4 requests a second</button>}
          {providers.map((provider) => (
            <label key={provider.name}><i style={{ background: provider.color }} />{provider.title}<ConditionSelect provider={provider} /></label>
          ))}
        </div>

      </section>

      {!data && <Loading small>{status ? 'Loading the numbers' : 'Waking up the server'}</Loading>}
      {data && (
        <>
          <section>
            <dl className="figures">
              <div><dt>Requests answered</dt><dd>{share}</dd></div>
              <div><dt>Saved by a backup</dt><dd>{totals.rescued}</dd></div>
              <div><dt>Money spent</dt><dd>{dollars(totals.spent_usd)}</dd></div>
              <div><dt>Less than always using the first model</dt><dd>{dollars(totals.saved_usd)}</dd></div>
            </dl>

            <div className="charts">
              <StackedBars title="Who answered, every 10 seconds" buckets={data.buckets} series={answeredBy} step={data.step} />
              <Lines title="How long users waited" buckets={data.buckets} series={times} />
            </div>

          </section>

          <section className="grows">
            <h2>Providers</h2>
            <div className="scroll">
              <table>
                <thead><tr><th>Provider</th><th>Answered</th><th>Failed or too slow</th><th>Not asked, line closed or full</th><th>Typical time</th></tr></thead>
                <tbody>
                  {data.targets.length === 0 && <tr><td colSpan="5">No requests in the last 5 minutes</td></tr>}
                  {data.targets.map((t) => (
                    <tr key={t.id}><td>{titleOf(t.id)}</td><td>{t.answered}</td><td>{t.failed}</td><td>{t.skipped}</td><td>{t.median_ms == null ? 'No answer yet' : `${t.median_ms} ms`}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>

            <details>
              <summary>Show the numbers behind the charts</summary>
              <div className="scroll">
                <table>
                  <thead><tr><th>Time</th>{answeredBy.map((s) => <th key={s.name}>{s.name}</th>)}<th>Half faster than</th><th>Slowest 5% from</th></tr></thead>
                  <tbody>
                    {data.buckets.filter((b) => b.median_ms != null || b.failed + b.refused > 0).map((b) => (
                      <tr key={b.start}><td>{timeLabel(b.start)}</td>{answeredBy.map((s) => <td key={s.name}>{s.value(b)}</td>)}<td>{b.median_ms ?? 'None'}</td><td>{b.p95_ms ?? 'None'}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </section>
        </>
      )}
    </div>
  )
}
