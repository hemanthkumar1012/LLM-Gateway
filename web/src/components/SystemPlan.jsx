import { useEffect, useRef, useState } from 'react'
import useWidth from '../charts/useWidth'
import { parts, stories, tracks } from '../plan'
import { repo } from '../pages/HowItWorks'

const STEP_MS = 5200
const key = (a, b) => [a, b].sort().join(' ')

export default function SystemPlan() {
  const [story, setStory] = useState(0)
  const [step, setStep] = useState(0)
  const [playing, setPlaying] = useState(() => !matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [part, setPart] = useState(null)
  const [box, width] = useWidth(1100)
  const shape = width < 640 ? 'tall' : 'wide'
  const steps = stories[story][1]
  const now = steps[step]
  const dead = now.dead ?? []

  useEffect(() => {
    if (!playing) return
    const timer = setTimeout(() => (step < steps.length - 1 && box.current.getBoundingClientRect().bottom > 0 ? setStep(step + 1) : setPlaying(false)), STEP_MS)
    return () => clearTimeout(timer)
  }, [playing, story, step])

  const at = (id) => parts[id][shape]
  const bend = (a, b) => {
    const [[x1, y1], [x2, y2]] = [at(a), at(b)]
    if (shape === 'wide') { const m = (x1 + x2) / 2; return `C${m} ${y1} ${m} ${y2} ${x2} ${y2}` }
    const m = (y1 + y2) / 2
    return `C${x1} ${m} ${x2} ${m} ${x2} ${y2}`
  }
  const route = `M${at(now.path[0]).join(' ')}${now.path.slice(1).map((id, i) => bend(now.path[i], id)).join('')}`
  const lit = new Set(now.path.slice(1).map((id, i) => key(now.path[i], id)))
  const goTo = (s, i = 0) => { setStory(s); setStep(i); setPlaying(false); setPart(null) }

  return (
    <div className="plan">
      <div className="choices" role="group" aria-label="Stories">
        {stories.map(([name], i) => <button key={name} aria-pressed={i === story} onClick={() => { goTo(i); setPlaying(true) }}>{name}</button>)}
      </div>
      <div className="plan-body">
        <div className="drawing" ref={box}>
          <svg viewBox={shape === 'wide' ? '0 0 1180 600' : '0 0 400 500'} role="group" aria-label="Plan of the system">
            {tracks.map(([a, b]) => <path key={a + b} className={lit.has(key(a, b)) ? 'track lit' : 'track'} d={`M${at(a).join(' ')}${bend(a, b)}`} />)}
            <Runner key={`${story} ${step} ${shape}`} d={route} />
            {Object.entries(parts).map(([id, p]) => (
              <Part key={id} at={at(id)} part={p} tall={shape === 'tall'} dead={dead.includes(id)} lit={now.path.includes(id)} open={part === id} onOpen={() => setPart(part === id ? null : id)} />
            ))}
          </svg>
          {part && <p className="part-note" role="status"><strong>{parts[part].name}.</strong> {parts[part].note}</p>}
        </div>
        <div className="steps">
          <ol>
            {steps.map((s, i) => (
              <li key={s.title} className={i === step ? 'now' : i < step ? 'past' : ''}>
                <button aria-current={i === step ? 'step' : undefined} onClick={() => goTo(story, i)}>{s.title}</button>
                {i === step && <><p>{s.text}</p><a href={`${repo}/blob/main/${s.proof}`}>{s.proof}</a></>}
              </li>
            ))}
          </ol>
          <button className="small-button" onClick={() => { if (!playing && step === steps.length - 1) setStep(0); setPlaying(!playing) }}>{playing ? 'Pause' : 'Play'}</button>
        </div>
      </div>
    </div>
  )
}

function Part({ at: [x, y], part, tall, dead, lit, open, onOpen }) {
  const [w, h] = tall ? [112, 40] : [156, 54]
  const press = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpen() } }
  return (
    <g className={`part ${dead ? 'dead' : ''} ${lit ? 'lit' : ''}`} transform={`translate(${x - w / 2} ${y - h / 2})`} role="button" tabIndex="0" aria-expanded={open}
      aria-label={`${part.name}${dead ? ', not working' : ''}`} onClick={onOpen} onKeyDown={press}>
      <rect width={w} height={h} />
      {part.color && <rect className="stripe" width={tall ? 4 : 5} height={h} style={{ fill: part.color }} />}
      <text x={w / 2 + (part.color ? 4 : 0)} y={h / 2 + 5} textAnchor="middle" style={{ fontSize: tall ? 14 : 17 }}>{part.name}</text>
      {dead && <path className="cross" d={`M${w - 14} -7l14 14m0 -14l-14 14`} />}
    </g>
  )
}

// A signal that runs along the lit track once.
function Runner({ d }) {
  const path = useRef(null)
  const dot = useRef(null)
  useEffect(() => {
    const length = path.current.getTotalLength()
    const place = (s) => { if (!path.current) return; const p = path.current.getPointAtLength(s); dot.current.setAttribute('transform', `translate(${p.x} ${p.y})`) }
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return place(length)
    let frame
    const began = performance.now()
    const time = Math.min(3600, 500 + length * 2.2)
    const move = (now) => {
      const t = Math.min(1, (now - began) / time)
      place(length * (t < 0.5 ? 2 * t * t : 1 - (2 - 2 * t) ** 2 / 2))
      if (t < 1) frame = requestAnimationFrame(move)
    }
    frame = requestAnimationFrame(move)
    return () => cancelAnimationFrame(frame)
  }, [d])
  return <><path ref={path} d={d} fill="none" /><g ref={dot} className="runner"><circle r="8" /></g></>
}
