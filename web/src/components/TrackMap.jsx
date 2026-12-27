import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import spaced from '../spaced'
import useWidth from '../useWidth'

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

// Left to right, one row for each stop. On phones the map becomes a narrow strip beside the rows.
function sideways(width, count, row) {
  const narrow = width < 200
  const height = count * row
  const middle = height / 2
  const start = narrow ? 34 : Math.max(168, width * 0.36)
  const lead = narrow ? 8 : 30
  return {
    height,
    narrow,
    app: [narrow ? 10 : 44, middle],
    junction: [start, middle],
    inbound: `M${narrow ? 10 : 44} ${middle}H${start}`,
    lines: Array.from({ length: count }, (_, i) => {
      const end = row * (i + 0.5)
      const across = Math.min(Math.abs(end - middle), Math.max(0, width - start - lead - (narrow ? 14 : 44)))
      return `M${start} ${middle}h${lead}L${start + lead + across} ${end}H${width}`
    }),
    signals: Array.from({ length: count }, (_, i) => [width - (narrow ? 12 : 26), row * (i + 0.5) - (narrow ? 17 : 21)]),
    labels: narrow ? [] : [['Your app', 31, middle + 40, 'start'], ['Gateway', start, middle + 46, 'middle']],
  }
}

// Top to bottom, for the three providers of the home page on a phone.
function downwards(width) {
  const x = [width / 6, width / 2, (width * 5) / 6]
  const middle = width / 2
  return {
    height: 290,
    app: [middle, 26],
    junction: [middle, 118],
    inbound: `M${middle} 26V118`,
    lines: x.map((end) => `M${middle} 118V146L${end} 222V290`),
    signals: x.map((end) => [end + 19, 256]),
    labels: [['Your app', middle + 24, 31, 'start'], ['Gateway', middle + 30, 123, 'start']],
  }
}

function Train({ path, color, reverse, stopAt = 1, fade, duration, onArrive }) {
  const ref = useRef(null)

  useLayoutEffect(() => {
    const place = (progress) => {
      const length = path.getTotalLength() // the track changes when the window does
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
      if (fade) ref.current?.setAttribute('opacity', Math.min(1, (1 - t) * 2.5))
      if (t < 1) frame = requestAnimationFrame(tick)
      else onArrive()
    }
    place(0)
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [])

  return (
    <g ref={ref}>
      <rect x="-15" y="-8" width="30" height="16" rx="5" className="train" style={{ fill: color }} />
    </g>
  )
}

// stops: [{ target, color, breaker }]   runs: [{ number, attempts }]
// sent: how many requests have left so far. Their trains wait in the gateway until the answer is known.
export default function TrackMap({ stops, runs = [], sent = 0, row = 134, vertical = false, fast = false }) {
  const [box, width] = useWidth()
  const inbound = useRef(null)
  const lines = useRef([])
  const played = useRef(0)
  const nextTrain = useRef(0)
  const departed = useRef(sent)
  const onTheWay = useRef([])
  const [waiting, setWaiting] = useState(0)
  const [leaveApp] = useState(() => spaced())
  const [leaveGateway] = useState(() => spaced())
  const [trains, setTrains] = useState([])
  const map = vertical && width < 640 ? downwards(width || 360) : sideways(width || 900, stops.length, row)

  useEffect(() => {
    if (!width) return
    const still = reducedMotion() || document.hidden
    const starting = sent - departed.current
    const fresh = runs.filter((run) => run.number > played.current)
    const speed = fast || starting > 1 || fresh.length > 1 || onTheWay.current.length > 1 ? 0.6 : 1
    departed.current = sent
    for (let i = 0; i < starting; i++) onTheWay.current.push(still ? Promise.resolve() : ride(speed))
    if (fresh.length) played.current = fresh.at(-1).number
    for (const run of fresh) {
      const arrival = onTheWay.current.shift()
      if (!still) play(run, speed, arrival ?? ride(speed))
    }
    setWaiting(onTheWay.current.length)
  }, [runs, sent, width])

  const removeTrain = (id) => setTrains((all) => all.filter((train) => train.id !== id))

  // Sends one train and resolves with its id when it arrives. It stays there until it is removed.
  function send(path, options) {
    if (!path) return Promise.resolve(0)
    const id = ++nextTrain.current
    return new Promise((resolve) => {
      setTrains((all) => [...all, { id, path, ...options, onArrive: () => resolve(id) }])
    })
  }

  async function ride(speed) {
    await leaveApp()
    removeTrain(await send(inbound.current, { color: 'var(--ink)', duration: 650 * speed }))
  }

  async function play(run, speed, arrival) {
    await arrival
    await leaveGateway()
    for (const attempt of run.attempts) {
      if (attempt.outcome === 'breaker_open' || attempt.outcome === 'busy') continue
      const index = stops.findIndex((stop) => stop.target === attempt.target)
      const track = lines.current[index]
      if (!track) {
        // Gemini and the cache have no line on the public map: the answer comes straight from the gateway.
        if (attempt.outcome !== 'ok') continue
        removeTrain(await send(inbound.current, { color: 'var(--late)', reverse: true, duration: 650 * speed }))
        break
      }
      if (attempt.outcome === 'overtaken' || attempt.outcome === 'still_checking') {
        send(track, { color: 'var(--late)', stopAt: 0.62, fade: true, duration: 1300 * speed }).then(removeTrain)
        await pause(800 * speed)
        continue
      }
      const id = await send(track, { color: 'var(--ink)', duration: 850 * speed })
      if (attempt.outcome === 'ok') {
        const color = stops[index].color
        removeTrain(id)
        removeTrain(await send(track, { color, reverse: true, duration: 850 * speed }))
        removeTrain(await send(inbound.current, { color, reverse: true, duration: 650 * speed }))
        break
      }
      await pause(350 * speed)
      removeTrain(id)
    }
  }

  return (
    <div className="map" ref={box} style={{ height: map.height }}>
      <svg width={width || '100%'} height={map.height} role="img" aria-label="Track map: requests travel from your app through the gateway to one of the providers listed beside it">
        {map.lines.map((d, i) => (
          <path key={stops[i].target} ref={(el) => { lines.current[i] = el }} d={d} className={stops[i].breaker === 'open' ? 'track closed' : 'track'} style={{ stroke: stops[i].color }} />
        ))}
        <path ref={inbound} d={map.inbound} className="track" style={{ stroke: 'var(--ink)' }} />
        <circle cx={map.app[0]} cy={map.app[1]} r={map.narrow ? 7 : 13} className="station" />
        <circle cx={map.junction[0]} cy={map.junction[1]} r={map.narrow ? 11 : 19} className={waiting ? 'station waiting' : 'station'} />
        {map.signals.map(([x, y], i) => <circle key={stops[i].target} cx={x} cy={y} r="7" className={`signal ${stops[i].breaker ?? 'unknown'}`} />)}
        {map.labels.map(([text, x, y, anchor]) => <text key={text} x={x} y={y} textAnchor={anchor}>{text}</text>)}
        {trains.map((train) => <Train key={train.id} {...train} />)}
      </svg>
    </div>
  )
}
