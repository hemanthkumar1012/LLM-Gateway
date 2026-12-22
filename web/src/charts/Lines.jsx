import { useState } from 'react'
import useWidth from '../useWidth'
import { niceTop, timeLabel } from './scale'

const HEIGHT = 230
const LEFT = 66
const BOTTOM = 26

export default function Lines({ title, buckets, series, step = 10 }) {
  const [box, width] = useWidth()
  const [hover, setHover] = useState(null)
  const values = buckets.flatMap((b) => series.map((s) => b[s.key] ?? 0))
  const top = niceTop(Math.max(200, ...values))
  const slot = (width - LEFT) / buckets.length
  const x = (i) => LEFT + (i + 0.5) * slot
  const y = (value) => (HEIGHT - BOTTOM) * (1 - value / top) + 6 * (value / top)
  const shown = hover === null ? null : buckets[hover]

  // Quiet periods have no value, so the line breaks there instead of guessing.
  const path = (key) =>
    buckets.map((b, i) => (b[key] == null ? '' : `${buckets[i - 1]?.[key] == null ? 'M' : 'L'}${x(i)} ${y(b[key])}`)).join('')

  return (
    <figure className="chart">
      <figcaption>{title}</figcaption>
      <ul className="legend">
        {series.map((s) => <li key={s.key}><i style={{ background: s.color }} />{s.name}</li>)}
      </ul>
      <div ref={box} className="plot" onPointerLeave={() => setHover(null)}>
        {width > 0 && <svg width={width} height={HEIGHT} role="img" aria-label={`${title}. The numbers are in the table below.`}>
          {[0, top / 2, top].map((value) => (
            <g key={value}>
              <line x1={LEFT} x2={width} y1={y(value)} y2={y(value)} className="grid" />
              <text x={LEFT - 8} y={y(value) + 5} textAnchor="end">{value} ms</text>
            </g>
          ))}
          {hover !== null && <line x1={x(hover)} x2={x(hover)} y1="0" y2={HEIGHT - BOTTOM} className="crosshair" />}
          {series.map((s) => (
            <g key={s.key} style={{ color: s.color }}>
              <path d={path(s.key)} className="line" />
              {buckets.map((b, i) => b[s.key] != null && <circle key={b.start} cx={x(i)} cy={y(b[s.key])} r="4" className="dot" />)}
            </g>
          ))}
          {buckets.map((b, i) => <rect key={b.start} x={LEFT + i * slot} width={slot} y="0" height={HEIGHT - BOTTOM} fill="transparent" onPointerEnter={() => setHover(i)} />)}
          <text x={LEFT} y={HEIGHT - 5}>{timeLabel(buckets[0].start, step)}</text>
          <text x={width} y={HEIGHT - 5} textAnchor="end">Now</text>
        </svg>}
        {shown && (
          <div className="tip" style={{ left: Math.min(Math.max(0, x(hover) - 90), width - 180) }}>
            <strong>{timeLabel(shown.start, step)}</strong>
            {series.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.name} {shown[s.key] == null ? 'none' : `${shown[s.key]} ms`}</span>)}
          </div>
        )}
      </div>
    </figure>
  )
}
