import { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import chaos from '../../../bench/chaos.json'
import outage from '../../../bench/results.json'
import speed from '../../../bench/speed.json'
import ChaosTimeline from '../charts/ChaosTimeline'
import { ask, demoKeys } from '../api'
import TryIt from '../components/TryIt'
import Path from '../components/Path'
import ServiceLevel from '../components/ServiceLevel'
import TrackMap from '../components/TrackMap'
import { useGateway } from '../gateway'
import { lineState, providers } from '../providers'
import { aboveStations, firstView, signPlace } from '../scene/shot'
import Safe from '../components/Safe'

const Yard = lazy(() => import('../scene/Yard'))

const EVERY_MS = 3200
const PATIENCE = 40 // trains without any click, then the yard rests, because every train is a real request
const questions = ['Is my order on the way?', 'What is a circuit breaker?', 'Write a short thank-you note.', 'How do I reset my password?']

const chapters = [
  ['One line goes dark. The request arrives anyway.',
    'A line that fails or answers late is overtaken by the next one, often before anyone notices. After a few failures its signal turns red, and no request is sent there until a test succeeds.'],
  ['An engineer who is already awake.',
    'When a line closes, the AI engineer reads the log, tests every line, names the cause and suggests one change. You say yes or no. Then it checks that the change helped, and takes it back if it did not.'],
  ['New models are tested first.',
    'Replay the questions of last week on a new model and compare the answers. Then give it 5% of the traffic. If it is worse than the old one, it is taken off by itself.'],
]
const links = [null, ['/console/engineer', 'Practise with an outage'], ['/console/replays', 'Replay some questions']]

const case_ = (name) => outage.results.find((r) => r.case === name)
const before = case_('outage: one provider, no backup').outage
const after = case_('outage: backup + breaker + hedging').outage

export default function Home() {
  const { status, modes, changeMode } = useGateway()
  const [runs, setRuns] = useState([])
  const [last, setLast] = useState(null)
  const [flat, setFlat] = useState(false) // true when the device cannot draw the 3D yard
  const [moving, setMoving] = useState(false) // the yard has arrived, until then its still picture is shown
  const signs = useRef(null)
  const [story, setStory] = useState(false) // the visitor has scrolled past the first screen
  const place = useRef(0) // how far into the story, read by the yard for every picture it draws
  const [resting, setResting] = useState(false) // below the story the yard is replaced by a still picture
  const film = useRef(null)
  const opening = useRef(null)
  const number = useRef(0)
  const waiting = useRef(0)
  const [sent, setSent] = useState(0)
  const left = useRef(PATIENCE)
  const inSight = useRef(true)

  const lines = useMemo(() => providers.map((p) => ({
    breaker: status?.targets.find((t) => t.id === p.target)?.breaker,
    working: (modes[p.name] ?? 'ok') === 'ok',
  })), [status, modes])

  async function send() {
    const began = performance.now()
    waiting.current += 1
    setSent((n) => n + 1)
    let result
    try {
      result = await ask({ key: demoKeys.search, route: 'demo', prompt: questions[number.current % questions.length], maxTokens: 40 })
    } catch (error) {
      result = { attempts: error.attempts ?? [], error: error.message }
    }
    waiting.current -= 1
    const run = { ...result, number: ++number.current, began, stops: result.attempts }
    run.attempts = result.attempts.map((a) => ({ ...a, line: providers.findIndex((p) => p.target === a.target) }))
    setRuns((all) => [...all, run].slice(-40))
  }

  const connected = Boolean(status)
  useEffect(() => {
    if (!connected) return
    send()
    const timer = setInterval(() => {
      if (document.hidden || !inSight.current || left.current <= 0 || waiting.current > 1) return
      left.current -= 1
      send()
    }, EVERY_MS)
    return () => clearInterval(timer)
  }, [connected])

  useEffect(() => {
    const follow = () => {
      const seen = -film.current.getBoundingClientRect().top / opening.current.offsetHeight
      place.current = Math.min(chapters.length, Math.max(0, seen))
      setStory(seen > 0.5)
      inSight.current = seen < chapters.length + 1
      setResting(seen > chapters.length + 0.12)
    }
    follow()
    window.addEventListener('scroll', follow, { passive: true })
    return () => window.removeEventListener('scroll', follow)
  }, [])

  // Over the still picture the page places the line cards itself, later the yard does it.
  useLayoutEffect(() => {
    if (moving || flat) return
    const hang = () => {
      const { clientWidth: w, clientHeight: h } = signs.current.parentElement
      signs.current.style.translate = signPlace(firstView(aboveStations, w, h), signs.current.offsetWidth, w)
    }
    hang()
    document.fonts?.ready.then(() => signs.current && hang())
    window.addEventListener('resize', hang)
    return () => window.removeEventListener('resize', hang)
  }, [moving, flat])

  function burst() {
    left.current = PATIENCE
    for (let i = 0; i < 8; i++) setTimeout(send, i * 60)
  }

  async function toggle(name, working) {
    left.current = PATIENCE
    await changeMode(name, working ? 'error' : 'ok').catch(() => {})
    send()
  }

  const controls = providers.map((p, i) => (
    <div key={p.name} className="line-control" style={{ '--line': p.color }}>
      <strong>{p.maker} <b>{p.model}</b></strong>
      <span className="tag">Simulated</span>
      <span className={`state ${lines[i].working ? lines[i].breaker ?? '' : 'open'}`}>{lines[i].working ? lineState[lines[i].breaker] ?? 'Connecting' : lines[i].breaker === 'open' ? 'Line closed' : 'Not answering'}</span>
      <button onClick={() => toggle(p.name, lines[i].working)} disabled={!status}>{lines[i].working ? 'Cut the line' : 'Repair'}</button>
    </div>
  ))

  return (
    <div className="home">
      <div className="film" ref={film}>
        <div className={`scene${story ? ' story' : ''}${resting ? ' gone' : ''}`}>
          {flat
            ? <div className="flat"><TrackMap stops={providers.map((p, i) => ({ ...p, breaker: lines[i].breaker }))} runs={runs.map((r) => ({ ...r, attempts: r.stops }))} sent={sent} row={84} fast />{controls}</div>
            : (
              <>
                <div className="still" />
                <Safe quiet>
                  <Suspense fallback={null}>
                    <Yard names={providers.map((p) => p.title)} lines={lines} runs={runs} place={place} resting={resting} signs={signs} onArrive={setLast} onReady={() => setMoving(true)} onProblem={() => setFlat(true)} />
                  </Suspense>
                </Safe>
                <div className="signs" ref={signs}>{controls}</div>
              </>
            )}
        </div>

        <section className="opening" ref={opening}>
          <h1>When an AI provider fails, your users should not notice.</h1>
          <p>One address for every AI model. LLM Gateway finds another way when a line is down, keeps costs in check, and repairs itself with your approval.</p>
          <div className="actions">
            <Link className="button primary large" to="/console">Open a workspace</Link>
            <button className="large" onClick={burst} disabled={!status}>Send 8 requests</button>
          </div>
          <p className="telegraph" role="status">
            {!status ? 'Waking up the free server. This can take a minute.'
              : !moving && !flat ? <span className="starting"><i aria-hidden="true" />Getting the AI requests ready</span>
              : !last ? 'Real AI requests to the gateway. Cut a line and watch them find another way.'
                : last.error ? last.error
                  : <><Path stops={last.stops} /> <span>{last.ms} ms</span></>}
          </p>
        </section>

        {chapters.map(([title, text], i) => (
          <section key={title} className="chapter">
            <div>
              <h2>{title}</h2>
              <p>{text}</p>
              {links[i] && <Link to={links[i][0]}>{links[i][1]}</Link>}
              {i === 0 && <button onClick={() => toggle('alpha', lines[0].working)} disabled={!status}>{lines[0].working ? 'Cut the first line' : 'Repair the first line'}</button>}
            </div>
          </section>
        ))}

        <div className="after">
          <ServiceLevel runs={runs} />

          <section className="band plug">
            <div>
              <h2>Change one address, keep your code</h2>
              <p>It speaks the OpenAI format, so the libraries you already use keep working, with streaming, tool calls and checked JSON. Behind it you can use Gemini, OpenAI, Anthropic, Groq, OpenRouter or DeepSeek.</p>
            </div>
            <TryIt />
          </section>

          <section className="band dark">
            <h2>We broke five things on purpose</h2>
            <p>
              A killed server, a silent provider, a frozen Redis, a killed Redis, and every gateway replaced under load.
              {' '}{chaos.all.answered_pct}% of {chaos.all.requests.toLocaleString()} requests were answered, and the bill stayed inside the budget.
            </p>
            <ChaosTimeline />
            <Link className="button on-dark" to="/architecture">See how it is built</Link>
          </section>

          <section className="band measured">
            <h2>Measured, not promised</h2>
            <dl>
              <div><dt>of requests answered while the main provider was down. Without the gateway it was {before.success_pct}%.</dt><dd>{after.success_pct}%</dd></div>
              <div><dt>added to a typical request</dt><dd>{outage.results[0].added_p50_ms} ms</dd></div>
              <div><dt>requests a second on one processor core, after a rewrite that made it four times faster</dt><dd>{Math.round(speed.after.requests_per_second_per_core / 10) * 10}</dd></div>
            </dl>
            <p className="quiet">Simulated providers on a 2-core machine. <Link to="/results">All tests and how to repeat them</Link></p>
          </section>

          <section className="band kit">
            <h2>What a team gets</h2>
            <ul>
              <li><strong>Limits that hold</strong>Budgets and rate limits for each key. The cost is held before the call, so a burst cannot overspend.</li>
              <li><strong>Personal data stays home</strong>E-mail addresses, phone numbers, Aadhaar, PAN and card numbers are hidden from providers.</li>
              <li><strong>Reliability targets</strong>Say how many requests must be good. Alerts come when the error budget is used too fast.</li>
              <li><strong>A design studio</strong>Every order of your providers, compared on your own traffic, with cost and waiting time.</li>
              <li><strong>Roles</strong>Owners, editors and viewers, with a log of who changed what.</li>
              <li><strong>Alerts</strong>A message in Slack, Discord or Google Chat when a line closes or a budget runs low.</li>
              <li><strong>Answers that fit</strong>JSON is checked against your schema. If it does not fit, the next model is asked.</li>
              <li><strong>A router that learns</strong>Votes from users send simple work to cheaper models that are good enough.</li>
            </ul>
          </section>

          <div className="more">
            <Link to="/live"><strong>Try the live map</strong> Write your own request, choose a failure, and follow it step by step.</Link>
            <Link to="/agent"><strong>Talk to the agent</strong> It checks orders and policies, and asks you before it gives a refund.</Link>
            <Link to="/monitor"><strong>Watch the numbers</strong> Send traffic, break a provider, and see what users would feel.</Link>
          </div>
        </div>
      </div>
    </div>
  )
}
