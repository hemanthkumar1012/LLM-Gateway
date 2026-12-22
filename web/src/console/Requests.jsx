import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import Path from '../components/Path'
import { describe, money, titleOf } from '../providers'
import { get } from './api'
import { clock, statusText } from './format'
import useData from './useData'

const filters = [['all', 'All'], ['rescued', 'Saved by a backup'], ['failed', 'Failed'], ['cached', 'From the cache']]

export default function Requests() {
  const [show, setShow] = useState('all')
  const { data: first, reload } = useData(`/requests?show=${show}`)
  const [older, setOlder] = useState([])
  const [atEnd, setAtEnd] = useState(false)
  const [open, setOpen] = useState(null)

  useEffect(() => { setOlder([]); setAtEnd(false) }, [first])

  const rows = [...(first ?? []), ...older]

  async function more() {
    const next = await get(`/requests?show=${show}&before=${rows.at(-1).at_ms}`)
    setOlder([...older, ...next])
    setAtEnd(next.length < 50)
  }

  return (
    <>
      <header className="room-head"><h1>Requests</h1><div className="actions"><a className="button" href="/api/requests.csv" download>Download as CSV</a><button onClick={reload}>Refresh</button></div></header>
      <div className="choices" role="group" aria-label="Show">
        {filters.map(([value, title]) => <button key={value} aria-pressed={show === value} onClick={() => setShow(value)}>{title}</button>)}
      </div>
      <div className="scroll">
        <table className="requests">
          <thead><tr><th>Time</th><th>Route</th><th>Result</th><th>Answered by</th><th>Took</th><th>Tokens</th><th>Cost</th></tr></thead>
          <tbody>
            {first && !rows.length && <tr><td colSpan="7">{show === 'all' ? <>No requests yet. Send one from the <Link to="/console/playground">playground</Link>.</> : 'None of these yet.'}</td></tr>}
            {rows.map((r) => (
              <tr key={r.id}>
                <td><button className="link" onClick={() => setOpen(r)}>{clock(r.at_ms)}</button></td>
                <td>{r.route}</td>
                <td className={r.status === 'ok' ? '' : 'bad'}>{statusText(r.status)}{r.rescued && r.status === 'ok' && ', by a backup'}</td>
                <td>{r.target ? titleOf(r.target) : 'Nobody'}</td>
                <td>{r.ms} ms</td>
                <td>{r.tokens_in + r.tokens_out}</td>
                <td>{money(r.cost_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length >= 50 && !atEnd && <button onClick={more}>Show older requests</button>}
      <Detail request={open} onClose={() => setOpen(null)} />
    </>
  )
}

function Detail({ request, onClose }) {
  const dialog = useRef(null)
  useEffect(() => {
    if (request) dialog.current.showModal()
  }, [request])
  return (
    <dialog ref={dialog} onClose={onClose} onClick={(e) => { if (e.target === dialog.current) dialog.current.close() }} aria-label="Request">
      {request && (
        <div className="detail">
          <header className="room-head">
            <h2>{statusText(request.status)} in {request.ms} ms</h2>
            <button onClick={() => dialog.current.close()}>Close</button>
          </header>
          <Timetable request={request} />
          <dl className="facts-list">
            <div><dt>Time</dt><dd>{clock(request.at_ms)}</dd></div>
            <div><dt>Route</dt><dd>{request.route}</dd></div>
            <div><dt>Key</dt><dd>{request.key ?? 'Deleted key'}</dd></div>
            <div><dt>Tokens</dt><dd>{request.tokens_in} in, {request.tokens_out} out</dd></div>
            <div><dt>Cost</dt><dd>${request.cost_usd.toFixed(6)}</dd></div>
            <div><dt>Sent as a stream</dt><dd>{request.streamed ? 'Yes' : 'No'}</dd></div>
            <div><dt>Personal data hidden</dt><dd>{Object.entries(request.masked).map(([k, n]) => `${n} ${k.toLowerCase()}`).join(', ') || 'None found'}</dd></div>
          </dl>
          {request.question
            ? <><h3>Question, as the provider saw it</h3><p className="kept">{request.question}</p><h3>Answer</h3><p className="kept">{request.answer || 'No answer'}</p></>
            : <p className="quiet small">The text was not kept. You can switch that on in <Link to="/console/settings">Settings</Link>.</p>}
        </div>
      )}
    </dialog>
  )
}

// Like a railway timetable: one row for each line, and a bar from departure to arrival.
function Timetable({ request }) {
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
