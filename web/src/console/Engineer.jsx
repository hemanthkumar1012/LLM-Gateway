import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { titleOf } from '../providers'
import { get, post, put } from './api'
import { useWorkspace } from './Console'
import { ago } from './format'
import useData from './useData'
import Loading from '../components/Loading'

const states = {
  working: 'Working on it', waiting: 'Waiting for your decision', fixed: 'Fixed', undone: 'Taken back', dismissed: 'Closed without a change', healthy: 'Nothing wrong',
}
const titles = {
  look: 'Read the log', test: 'Tested every line', tool: 'Looked closer', reason: 'Found the cause', decision: 'Decision',
  apply: 'Made the change', watch: 'Checked the result', undo: 'Took it back', done: 'Finished', problem: 'Stopped',
}
const time = (ms) => new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

export default function Engineer() {
  const { mayEdit } = useWorkspace()
  const [search, setSearch] = useSearchParams()
  const { data, reload } = useData('/incidents', 1500)
  const { data: live, setData: setLive } = useData('/live', 3000)
  const { data: routes } = useData('/routes')
  const { data: connected } = useData('/providers')
  const [useModel, setUseModel] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  if (!data || !routes || !connected) return <Loading>Loading the AI engineer</Loading>
  const { incidents, brain } = data
  const incident = incidents.find((i) => i.id === search.get('id')) ?? incidents[0]

  // A practice outage breaks a simulated provider only.
  const practice = routes.find((r) => connected.providers.find((p) => p.id === r.targets[0]?.provider_id)?.simulated)
  const slot = practice && connected.providers.find((p) => p.id === practice.targets[0].provider_id)
  const broken = connected.providers.filter((p) => p.simulated && live && live.lab[p.kind] !== 'ok')

  async function act(name, work) {
    setBusy(name)
    setError('')
    try {
      await work()
      setSearch({})
    } catch (e) {
      setError(e.message)
    }
    await reload()
    setBusy('')
  }

  const check = () => post('/incidents', { brain: brain && useModel ? brain : null })

  async function causeOutage() {
    const newest = incidents[0]?.id
    await put(`/lab/${slot.kind}`, { mode: 'error' })
    setLive((now) => now && { ...now, lab: { ...now.lab, [slot.kind]: 'error' } })
    for (let i = 0; i < 4; i++) {
      await Promise.allSettled(Array.from({ length: 4 }, () =>
        post('/playground', { model: practice.name, max_tokens: 60, messages: [{ role: 'user', content: 'Is my order on the way?' }] })))
    }
    // The engineer starts by itself when a line closes, unless it has just worked on another problem.
    const now = await get('/incidents')
    if (now.incidents[0]?.id === newest) await check()
  }

  async function repair() {
    await Promise.all(broken.map((p) => put(`/lab/${p.kind}`, { mode: 'ok' })))
    setLive((now) => now && { ...now, lab: Object.fromEntries(Object.keys(now.lab).map((k) => [k, 'ok'])) })
  }

  return (
    <>
      <header className="room-head">
        <h1>AI engineer</h1>
        {mayEdit && (
          <button className="primary" disabled={!!busy || incident?.state === 'working'} onClick={() => act('check', check)}>
            {busy === 'check' ? 'Starting' : 'Check everything now'}
          </button>
        )}
      </header>
      <p className="lead">
        It starts by itself when a line closes. It reads the log, tests every line, finds the cause and suggests one change.
        Nothing changes until you say yes. Then it checks that the change helped, and takes it back if it did not.
      </p>
      {brain
        ? <label className="check"><input type="checkbox" checked={useModel} onChange={(e) => setUseModel(e.target.checked)} /> Let the model behind {brain} do the thinking</label>
        : <p className="quiet small">No real model is connected, so it follows fixed rules for now. Put a real model first on any route, and that model will do the thinking.</p>}
      {error && <p className="problem" role="alert">{error}</p>}

      {practice && mayEdit && (
        <div className="practice">
          <div>
            <strong>{broken.length ? `${broken.map((p) => p.name).join(' and ')} ${broken.length > 1 ? 'are' : 'is'} broken on purpose` : 'Practise with an outage'}</strong>
            <p>{broken.length ? 'Repair it when you are done, then let the engineer check again. It can restore the old order.' : `Breaks the simulated provider ${slot.name} and sends 16 requests through ${practice.name}.`}</p>
          </div>
          {broken.length > 0
            ? <button disabled={!!busy} onClick={() => act('repair', repair)}>Repair {broken.map((p) => p.name).join(' and ')}</button>
            : <button disabled={!!busy || incident?.state === 'working'} onClick={() => act('outage', causeOutage)}>{busy === 'outage' ? 'Breaking it' : `Break ${slot.name}`}</button>}
        </div>
      )}

      {!incident && <p className="empty">No problems yet. That is good news.</p>}
      {incident && (
        <div className="case">
          <Case
            incident={incident}
            mayEdit={mayEdit}
            busy={!!busy}
            onDecide={(yes) => act('decide', () => post(`/incidents/${incident.id}/decision`, { yes }))}
            onUndo={() => act('undo', () => post(`/incidents/${incident.id}/undo`))}
          />
          {incidents.length > 1 && (
            <aside>
              <h2>Earlier</h2>
              <ul className="case-list">
                {incidents.map((i) => (
                  <li key={i.id}>
                    <button className={i.id === incident.id ? 'current' : ''} aria-current={i.id === incident.id} onClick={() => setSearch({ id: i.id })}>
                      <strong>{i.title}</strong>
                      <span>{states[i.state]}, {ago(i.created_at)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </aside>
          )}
        </div>
      )}
    </>
  )
}

function Case({ incident, mayEdit, busy, onDecide, onUndo }) {
  return (
    <article>
      <header>
        <h2>{incident.title}</h2>
        <p className={`state-tag ${incident.state}`} role="status">{states[incident.state]}</p>
      </header>
      <ol className={`track-log ${incident.state}`}>
        {incident.steps.map((step, i) => <Step key={i} step={step} />)}
        {incident.state === 'working' && <li className="now"><p>Working</p></li>}
        {incident.state === 'waiting' && (
          <li className="ask">
            <strong>Suggested change</strong>
            <p className="change">{incident.action}</p>
            {mayEdit
              ? <div className="actions"><button className="primary" disabled={busy} onClick={() => onDecide(true)}>Make this change</button><button disabled={busy} onClick={() => onDecide(false)}>Leave it as it is</button></div>
              : <p className="quiet">An editor or an owner has to decide this.</p>}
          </li>
        )}
      </ol>
      {incident.can_undo && mayEdit && <button disabled={busy} onClick={onUndo}>Take the change back</button>}
    </article>
  )
}

function Step({ step }) {
  return (
    <li className={step.kind === 'undo' || step.kind === 'problem' || step.good === false ? 'bad' : ''}>
      <div className="step-head"><strong>{titles[step.kind]}</strong><time>{time(step.at)}</time></div>
      <p>{step.text}</p>
      {step.tests && (
        <ul className="tests">
          {step.tests.map((t) => (
            <li key={t.line} className={t.ok ? 'good' : 'bad'}>
              <span>{titleOf(t.line)}</span><span>{t.ok ? `Answered in ${t.ms} ms` : t.why}</span>
            </li>
          ))}
        </ul>
      )}
      {step.result && <pre className="json">{step.result}</pre>}
      {step.kind === 'reason' && step.title && (
        <>
          {step.by !== 'rules' && <ul className="proof">{step.facts.map((f) => <li key={f}>{f}</li>)}</ul>}
          <p className="quiet small">
            {step.by === 'rules' ? 'Decided by fixed rules.' : `Decided by ${step.by}.`}
            {step.others?.length > 0 && ` Also noticed: ${step.others.join('; ')}.`}
          </p>
        </>
      )}
      {step.before && (
        <div className="orders">
          <div><span>Before</span><ol>{step.before.map((l) => <li key={l}>{titleOf(l)}</li>)}</ol></div>
          <div><span>After</span><ol>{step.after.map((l) => <li key={l}>{titleOf(l)}</li>)}</ol></div>
        </div>
      )}
    </li>
  )
}
