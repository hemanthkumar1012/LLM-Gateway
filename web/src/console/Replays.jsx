import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { money } from '../providers'
import { post } from './api'
import { useWorkspace } from './Console'
import { ago, dollars } from './format'
import PickLine from './PickLine'
import useData from './useData'
import Loading from '../components/Loading'

const verdicts = { better: 'New answer is better', equal: 'Equal', worse: 'New answer is worse', not_judged: 'Not judged', failed: 'Failed' }
const percent = (v) => `${Math.round(100 * v)}%`

export default function Replays() {
  const { id } = useParams()
  return id ? <Report key={id} id={id} /> : <Start />
}

function Start() {
  const { mayEdit } = useWorkspace()
  const navigate = useNavigate()
  const { data: routes } = useData('/routes')
  const { data: connected } = useData('/providers')
  const { data: replays } = useData('/replays', 4000)
  const [form, setForm] = useState({ route: '', source: 'samples', judge: '', count: 12, max_usd: 0.25 })
  const [target, setTarget] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const route = form.route || routes?.[0]?.name
  const { data: material } = useData(route ? `/replays/material/${encodeURIComponent(route)}` : '/me')

  if (!routes || !connected || !replays) return <Loading>Loading your replays</Loading>
  const set = (change) => setForm({ ...form, ...change })
  const providerName = (t) => connected.providers.find((p) => p.id === t.provider_id)?.name ?? 'Removed provider'
  const enough = form.source === 'samples' || material?.kept >= 5

  async function start(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const replay = await post('/replays', {
        ...form, route, judge: form.judge || null, count: Number(form.count), max_usd: Number(form.max_usd),
        target: { ...target, input_per_m: Number(target.input_per_m), output_per_m: Number(target.output_per_m) },
      })
      navigate(`/console/replays/${replay.id}`)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <>
      <h1>Replays</h1>
      <p className="lead">Ask a new model the questions your users have already asked, and compare the answers side by side. No user sees any of it.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {mayEdit && routes.length > 0 && (
        <form className="replay-form" onSubmit={start}>
          <div className="pair">
            <label>Route to compare with
              <select value={route} onChange={(e) => set({ route: e.target.value })}>{routes.map((r) => <option key={r.id}>{r.name}</option>)}</select>
            </label>
            <label>Questions
              <select value={form.source} onChange={(e) => set({ source: e.target.value })}>
                <option value="samples">{material?.samples ?? 12} sample questions</option>
                <option value="history">Real requests from the log ({material?.kept ?? 0} kept)</option>
              </select>
            </label>
          </div>
          {!enough && (
            <p className="notice">
              {material?.keep_text ? 'At least 5 kept requests are needed. Send some more through this route first.' : <>The text of requests is not kept yet. <Link to="/console/settings">Switch it on in Settings</Link>, or use the sample questions.</>}
            </p>
          )}
          <div className="new-model">
            <p className="field-title">New model</p>
            {target
              ? <p><strong>{providerName(target)} {target.model}</strong> <button type="button" className="link" onClick={() => setTarget(null)}>Choose another</button></p>
              : <PickLine providers={connected.providers} taken={[]} action="Choose this model" onPick={setTarget} />}
          </div>
          <div className="pair three">
            <label>Judge
              <select value={form.judge} onChange={(e) => set({ judge: e.target.value })}>
                <option value="">Nobody, I read them myself</option>
                {routes.map((r) => <option key={r.id} value={r.name}>The model behind {r.name}</option>)}
              </select>
            </label>
            <label>At most this many questions <input type="number" min="5" max="100" value={form.count} onChange={(e) => set({ count: e.target.value })} /></label>
            <label>Stop at this cost, in USD <input type="number" min="0.01" max="5" step="0.01" value={form.max_usd} onChange={(e) => set({ max_usd: e.target.value })} /></label>
          </div>
          <p className="quiet small">A judge reads each pair twice, with the order swapped. If the verdict changes with the order, the pair counts as equal.</p>
          <button className="primary" disabled={busy || !target || !enough}>{busy ? 'Starting' : 'Start the replay'}</button>
        </form>
      )}
      {replays.length > 0 && <h2>Earlier replays</h2>}
      <ul className="route-list">
        {replays.map((r) => (
          <li key={r.id}>
            <Link to={`/console/replays/${r.id}`}>
              <strong>{r.target.model}</strong>
              <Shares summary={r.summary} total={r.total} />
              <span className="quiet">Against {r.route}, {r.state === 'running' ? `${r.summary.done} of ${r.total} done` : ago(r.created_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  )
}

function Shares({ summary, total }) {
  const rest = total - summary.better - summary.equal - summary.worse
  const label = `${summary.better} better, ${summary.equal} equal, ${summary.worse} worse, ${rest} not judged`
  return (
    <span className="shares" role="img" aria-label={label} title={label}>
      {['better', 'equal', 'worse'].map((v) => summary[v] > 0 && <i key={v} className={v} style={{ flexGrow: summary[v] }}>{summary[v]}</i>)}
      {rest > 0 && <i className="rest" style={{ flexGrow: rest }} />}
    </span>
  )
}

function Report({ id }) {
  const { mayEdit } = useWorkspace()
  const [running, setRunning] = useState(true)
  const { data: replay, error, reload } = useData(`/replays/${id}`, running ? 1500 : 0)
  const { data: routes } = useData('/routes')
  const [only, setOnly] = useState('all')

  if (error && !replay) return <p className="problem">{error}</p>
  if (!replay) return <Loading>Loading this replay</Loading>
  if (running && replay.state !== 'running') setRunning(false)

  const s = replay.summary
  const rows = replay.results.filter((r) => only === 'all' || r.verdict === only)
  const route = routes?.find((r) => r.name === replay.route)
  const clear = s.judged >= 5 && s.worse_high < 0.4 && s.better >= s.worse

  return (
    <>
      <p><Link to="/console/replays">All replays</Link></p>
      <header className="room-head">
        <h1>{replay.target.model} against {replay.route}</h1>
        {replay.state === 'running' && mayEdit && <button onClick={() => post(`/replays/${id}/stop`).then(reload)}>Stop</button>}
      </header>
      <p className="lead">
        Both were asked {replay.total} {replay.source === 'samples' ? 'sample questions' : 'real requests'}. {replay.state === 'running' ? `${s.done} done so far.` : replay.why}
      </p>
      {replay.state === 'running' && <progress value={s.done} max={replay.total} aria-label="Progress" />}

      {s.judged > 0 && (
        <section className="score">
          <Shares summary={s} total={s.judged} />
          <ul className="legend">
            <li><i className="dot-key better" />{s.better} better</li><li><i className="dot-key equal" />{s.equal} equal</li><li><i className="dot-key worse" />{s.worse} worse</li>
          </ul>
          <p>
            {clear ? 'The new model looks safe to try.' : s.worse > s.better ? 'The old line gave the better answers more often.' : 'There is not enough proof yet.'} With {s.judged} judged pairs,
            the true share of worse answers is between {percent(s.worse_low)} and {percent(s.worse_high)}.
          </p>
        </section>
      )}
      <dl className="figures">
        <div><dt>Typical time before</dt><dd>{s.old_ms === null ? 'Not yet' : `${s.old_ms} ms`}</dd></div>
        <div><dt>Typical time with the new model</dt><dd>{s.new_ms === null ? 'Not yet' : `${s.new_ms} ms`}</dd></div>
        <div><dt>Cost of the new answers, was {dollars(s.old_usd)}</dt><dd>{dollars(s.new_usd)}</dd></div>
        <div><dt>This replay cost</dt><dd>{dollars(s.spent_usd)}</dd></div>
      </dl>
      {replay.state !== 'running' && route && s.done > s.failed && (
        <p className="next-step"><Link className="button" to={`/console/routes/${route.id}`}>Try it on live traffic</Link> <span className="quiet">A trial gives it a small share, and takes it off by itself if it is worse.</span></p>
      )}

      <div className="room-head">
        <h2>Side by side</h2>
        <div className="choices" role="group" aria-label="Show">
          {['all', 'better', 'equal', 'worse', 'failed'].map((v) => <button key={v} aria-pressed={only === v} onClick={() => setOnly(v)}>{v[0].toUpperCase() + v.slice(1)}</button>)}
        </div>
      </div>
      {!rows.length && <p className="empty">{replay.state === 'running' ? 'The first answers arrive in a moment.' : 'None.'}</p>}
      <ol className="compare">
        {rows.map((r, i) => (
          <li key={i}>
            <header><strong>{r.question}</strong><span className={`mark ${r.verdict}`}>{verdicts[r.verdict]}</span></header>
            {r.reason && <p className="quiet small">{r.reason}</p>}
            {r.new !== null && (
              <div className="sides two">
                <div className="reply"><p className="facts quiet">Before: {r.old_ms} ms, {money(r.old_cost / 1e6)}</p><p className="text">{r.old}</p></div>
                <div className="reply"><p className="facts quiet">New: {r.new_ms} ms, {money(r.new_cost / 1e6)}</p><p className="text">{r.new}</p></div>
              </div>
            )}
          </li>
        ))}
      </ol>
    </>
  )
}
