import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { modes, providers } from '../providers'

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

// Track map: one line in, three lines out. It runs left to right on wide screens, top to bottom on phones.
function layout(width) {
  if (width < 640) {
    const x = [width / 6, width / 2, (width * 5) / 6]
    const middle = width / 2
    return {
      height: 290,
      app: [middle, 26],
      junction: [middle, 118],
      inbound: `M${middle} 26V118`,
      lines: x.map((end) => `M${middle} 118V146L${end} 222V290`),
      signals: x.map((end) => [end + 19, 256]),
    }
  }
  const y = [66, 200, 334]
  const start = width * 0.36
  return {
    height: 400,
    app: [44, 200],
    junction: [start, 200],
    inbound: `M44 200H${start}`,
    lines: y.map((end) => `M${start} 200h30l${Math.abs(end - 200)} ${end - 200}H${width}`),
    signals: y.map((end) => [start + 215, end - 21]),
  }
}

function Train({ path, color, reverse, stopAt = 1, duration, onArrive }) {
  const ref = useRef(null)

  useLayoutEffect(() => {
    const length = path.getTotalLength()
    const place = (progress) => {
      const at = (reverse ? 1 - progress : progress) * length
      const a = path.getPointAtLength(Math.max(0, at - 1))
      const b = path.getPointAtLength(Math.min(length, at + 1))
      const angle = (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI
      ref.current?.setAttribute('transform', `translate(${(a.x + b.x) / 2} ${(a.y + b.y) / 2}) rotate(${angle})`)
    }
    let frame
    let started
    const tick = (now) => {
      started ??= now
      const t = Math.min(1, (now - started) / duration)
      place((1 - (1 - t) ** 2) * stopAt)
      if (t < 1) frame = requestAnimationFrame(tick)
      else onArrive()
    }
    place(0)
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [])

  return (
    <g ref={ref}>
      <rect x="-15" y="-8" width="30" height="16" rx="5" fill={color} stroke="#fff" strokeWidth="2.5" />
    </g>
  )
}

export default function Junction({ runs, status, providerModes, onModeChange }) {
  const box = useRef(null)
  const inbound = useRef(null)
  const lines = useRef([])
  const played = useRef(0)
  const nextTrain = useRef(0)
  const [width, setWidth] = useState(0)
  const [trains, setTrains] = useState([])

  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)))
    observer.observe(box.current)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!width) return
    const fresh = runs.filter((run) => run.number > played.current)
    if (!fresh.length) return
    played.current = fresh.at(-1).number
    if (reducedMotion()) return
    fresh.forEach((run, i) => pause(i * 90).then(() => play(run, fresh.length > 1 ? 0.6 : 1)))
  }, [runs, width])

  const remove = (id) => setTrains((all) => all.filter((train) => train.id !== id))

  // Sends one train and resolves with its id when it arrives. It stays there until it is removed.
  function send(path, options) {
    if (!path) return Promise.resolve(0)
    const id = ++nextTrain.current
    return new Promise((resolve) => {
      setTrains((all) => [...all, { id, path, ...options, onArrive: () => resolve(id) }])
    })
  }

  async function play(run, speed) {
    const parked = []
    remove(await send(inbound.current, { color: '#14213a', duration: 650 * speed }))
    for (const attempt of run.attempts) {
      const index = providers.findIndex((p) => p.target === attempt.target)
      const track = lines.current[index]
      if (!track || attempt.outcome === 'breaker_open' || attempt.outcome === 'busy') continue
      if (attempt.outcome === 'overtaken' || attempt.outcome === 'still_checking') {
        send(track, { color: '#7b8698', stopAt: 0.62, duration: 1300 * speed }).then((id) => parked.push(id))
        await pause(800 * speed)
        continue
      }
      const id = await send(track, { color: '#14213a', duration: 850 * speed })
      if (attempt.outcome === 'ok') {
        remove(id)
        remove(await send(track, { color: providers[index].color, reverse: true, duration: 850 * speed }))
        remove(await send(inbound.current, { color: providers[index].color, reverse: true, duration: 650 * speed }))
        break
      }
      await pause(350 * speed)
      remove(id)
    }
    await pause(300)
    parked.forEach(remove)
  }

  const map = layout(width || 900)
  const breakerOf = (provider) => status?.targets.find((t) => t.id === provider.target)

  return (
    <div className="junction">
      <div className="map" ref={box} style={{ height: map.height }}>
        <svg width={width || '100%'} height={map.height} role="img" aria-label="Track map: requests travel from your app through the gateway to one of three providers">
          {map.lines.map((d, i) => {
            const closed = breakerOf(providers[i])?.breaker === 'open'
            return (
              <path key={providers[i].name} ref={(el) => (lines.current[i] = el)} d={d} className={closed ? 'track closed' : 'track'} stroke={providers[i].color} />
            )
          })}
          <path ref={inbound} d={map.inbound} className="track" stroke="#14213a" />
          <circle cx={map.app[0]} cy={map.app[1]} r="13" className="station" />
          <circle cx={map.junction[0]} cy={map.junction[1]} r="19" className="station" />
          {map.signals.map(([x, y], i) => (
            <circle key={providers[i].name} cx={x} cy={y} r="7" className={`signal ${breakerOf(providers[i])?.breaker ?? 'unknown'}`} />
          ))}
          <text x={map.app[0] + (width < 640 ? 24 : -13)} y={map.app[1] + (width < 640 ? 5 : 40)}>Your app</text>
          <text x={map.junction[0] + (width < 640 ? 30 : 0)} y={map.junction[1] + (width < 640 ? 5 : 46)} textAnchor={width < 640 ? 'start' : 'middle'}>Gateway</text>
          {trains.map((train) => <Train key={train.id} {...train} />)}
        </svg>
      </div>

      <ul className="terminals">
        {providers.map((provider) => {
          const target = breakerOf(provider)
          const state = { closed: 'Line open', half_open: 'Testing the line', open: 'Line closed' }[target?.breaker]
          return (
            <li key={provider.name} style={{ '--line': provider.color }}>
              <strong>{provider.title}</strong>
              <span className="note">{provider.note}</span>
              <select aria-label={`Condition of ${provider.title}`} value={providerModes[provider.name] ?? 'ok'} disabled={!status} onChange={(e) => onModeChange(provider.name, e.target.value)}>
                {modes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              <span className={`state ${target?.breaker ?? ''}`}>{state ?? 'Connecting'}</span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
