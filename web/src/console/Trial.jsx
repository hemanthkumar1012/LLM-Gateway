import { useEffect, useState } from 'react'
import { money } from '../providers'
import { post } from './api'
import PickLine from './PickLine'
import useData from './useData'
import useTraffic from './useTraffic'

const shares = [[0.05, '5%'], [0.1, '10%'], [0.25, '25%'], [0.5, '50%']]
const verdicts = {
  worse: 'Worse than the old line',
  as_good: 'As good as the old line',
  unsure: 'Not sure yet',
  no_votes: 'No votes yet, so not compared',
}
const endings = { rolled_back: 'Taken off automatically', stopped: 'You stopped it', promoted: 'It is now the first line' }
const percent = (v) => `${(100 * v).toFixed(v > 0 && v < 0.1 ? 1 : 0)}%`

// A new line gets a small share of the traffic until the numbers are clear.
export default function Trial({ route, providers, changed, onSaved }) {
  const running = route.release?.state === 'running'
  const { data: trial, reload } = useData(`/routes/${route.id}/release`, running ? 1500 : 0)
  const [error, setError] = useState('')
  const nameOf = (t) => `${providers.find((p) => p.id === t.provider_id)?.name ?? 'Removed provider'} ${t.model}`

  // The gateway can end the trial at any moment.
  useEffect(() => { if (running && trial && trial.state !== 'running') onSaved() }, [trial?.state])

  async function act(work) {
    setError('')
    try {
      await work()
      await onSaved()
      await reload()
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <section className="trial">
      <h2>Try a new model safely</h2>
      <p className="lead">
        The new line gets a small share of the traffic. If it fails, the old lines still answer, so nobody loses an answer.
        If it is clearly worse, it is taken off by itself.
      </p>
      {error && <p className="problem" role="alert">{error}</p>}
      {trial && <Scores trial={trial} name={nameOf(trial.target)} old={nameOf(route.targets[0])} running={running} />}
      {running
        ? <Controls route={route} providers={providers} trial={trial} onEnd={(promote) => act(() => post(`/routes/${route.id}/release/end`, { promote }))} />
        : <Start route={route} providers={providers} nameOf={nameOf} changed={changed} onStart={(body) => act(() => post(`/routes/${route.id}/release`, body))} />}
    </section>
  )
}

function Scores({ trial, name, old, running }) {
  const { average } = trial
  return (
    <div className="scores">
      <h3>
        {running
          ? `${name} gets ${percent(trial.share)} of the traffic`
          : `Last trial, ${name}: ${endings[trial.state].toLowerCase()}`}
      </h3>
      {trial.why && <p className="bad-news">{trial.why[0].toUpperCase() + trial.why.slice(1)}.</p>}
      {running && trial.ready && <p className="success">It is as good as the old line in every check. You can put it first.</p>}
      <ul className="legend">
        <li><i className="dot-key old" />{trial.state === 'promoted' ? 'Old line' : old}</li>
        <li><i className="dot-key new" />{name}</li>
      </ul>
      {trial.checks.filter((c) => c.verdict !== 'no_votes' || running).map((c) => <Check key={c.key} check={c} slowMs={trial.slow_ms} />)}
      <p className="quiet small">
        A bar shows every rate that is still believable, and the mark shows what was seen. Bars shrink as requests arrive.
        A line is called worse only when the bars no longer touch.
      </p>
      <p className="averages">
        Average time {average.old.ms === null ? 'unknown' : `${average.old.ms} ms`} before, {average.new.ms === null ? 'unknown' : `${average.new.ms} ms`} with the new line.
        Average cost {average.old.cost_usd === null ? 'unknown' : money(average.old.cost_usd)} before, {average.new.cost_usd === null ? 'unknown' : money(average.new.cost_usd)} with the new line.
      </p>
    </div>
  )
}

function Check({ check, slowMs }) {
  const title = check.key === 'slow' ? `Slower than ${slowMs} ms` : check.title
  const highest = Math.max(check.old.high, check.new.high)
  const end = [0.1, 0.25, 0.5, 1].find((v) => highest <= v) ?? 1
  return (
    <div className="check-row">
      <strong>{title}</strong>
      <div className="ranges">
        {['old', 'new'].map((arm) => {
          const { low, high, rate, bad, total } = check[arm]
          return (
            <div key={arm} className="range" role="img" aria-label={`${arm === 'old' ? 'Old' : 'New'} line: ${bad} of ${total}, believable from ${percent(low)} to ${percent(high)}`}>
              <div className="lane">
                <i className={arm} style={{ left: `${(100 * low) / end}%`, width: `${Math.max(0.8, (100 * (high - low)) / end)}%` }} />
                {rate !== null && <b style={{ left: `${(100 * rate) / end}%` }} />}
              </div>
              <span>{bad} of {total}</span>
            </div>
          )
        })}
        <div className="range ends"><div><span>0%</span><span>{percent(end)}</span></div><span /></div>
      </div>
      <span className={`verdict ${check.verdict}`}>{verdicts[check.verdict]}</span>
    </div>
  )
}

function Controls({ route, providers, trial, onEnd }) {
  const lines = [...route.targets, route.release.target]
  const simulated = lines.every((t) => providers.find((p) => p.id === t.provider_id)?.simulated)
  const { left, start, stop } = useTraffic(route.name, 7)
  function promote() {
    if (trial?.ready || window.confirm('The numbers are not clear yet. Put the new line first anyway?')) onEnd(true)
  }
  return (
    <div className="actions">
      <button type="button" className={trial?.ready ? 'primary' : ''} onClick={promote}>Put it first</button>
      <button type="button" onClick={() => onEnd(false)}>Stop the trial</button>
      {simulated && (left > 0
        ? <button type="button" onClick={stop}>Stop test traffic ({left} s left)</button>
        : <button type="button" className={trial?.ready ? '' : 'primary'} onClick={start}>Send test traffic for a minute</button>)}
    </div>
  )
}

function Start({ route, providers, nameOf, changed, onStart }) {
  const [target, setTarget] = useState(null)
  const [share, setShare] = useState(0.1)
  const [slow, setSlow] = useState(2000)

  if (route.learn) return <p className="quiet">This route lets votes choose the line. Switch that off below to try a new model here.</p>
  if (!target) return <PickLine providers={providers} taken={route.targets.slice(0, 1)} takenText="This model is already the first line." action="Choose this model" onPick={setTarget} />
  return (
    <div className="start-trial">
      <p><strong>{nameOf(target)}</strong> <button type="button" className="link" onClick={() => setTarget(null)}>Choose another</button></p>
      <fieldset>
        <legend>Price for 1M tokens, in USD</legend>
        <label>In <input type="number" min="0" step="any" value={target.input_per_m} onChange={(e) => setTarget({ ...target, input_per_m: e.target.value })} /></label>
        <label>Out <input type="number" min="0" step="any" value={target.output_per_m} onChange={(e) => setTarget({ ...target, output_per_m: e.target.value })} /></label>
      </fieldset>
      <div>
        <p className="small-title">Share of the traffic</p>
        <div className="choices" role="group" aria-label="Share of the traffic">
          {shares.map(([value, label]) => <button type="button" key={value} aria-pressed={share === value} onClick={() => setShare(value)}>{label}</button>)}
        </div>
      </div>
      <fieldset>
        <legend>An answer is slow after</legend>
        <label><input type="number" min="50" max="60000" value={slow} onChange={(e) => setSlow(e.target.value)} /> ms</label>
      </fieldset>
      <button
        type="button"
        className="primary"
        disabled={changed}
        onClick={() => onStart({ share, slow_ms: Math.round(Number(slow)), target: { ...target, input_per_m: Number(target.input_per_m), output_per_m: Number(target.output_per_m) } })}
      >
        Start the trial
      </button>
      {changed && <p className="quiet small">Save the route first.</p>}
    </div>
  )
}
