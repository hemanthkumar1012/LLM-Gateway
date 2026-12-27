import { useState } from 'react'
import useWidth from '../useWidth'
import { niceTop, timeLabel } from './scale'

const HEIGHT = 230
const LEFT = 38
const BOTTOM = 26

export default function StackedBars({ title, buckets, series, step, empty = 'No requests' }) {
  const [box, width] = useWidth()
  const [hover, setHover] = useState(null)
  const total = (bucket) => series.reduce((sum, s) => sum + s.value(bucket), 0)
  const top = niceTop(Math.max(4, ...buckets.map(total)))
  const slot = (width - LEFT) / buckets.length
  const y = (value) => (HEIGHT - BOTTOM) * (1 - value / top) + 6 * (value / top)
  const shown = hover === null ? null : buckets[hover]

  return (
    <figure className="chart">
      <figcaption>{title}</figcaption>
      <ul className="legend">
        {series.map((s) => <li key={s.name}><i style={{ background: s.color }} />{s.name}</li>)}
      </ul>
      <div ref={box} className="plot" onPointerLeave={() => setHover(null)}>
        {width > 0 && <svg width={width} height={HEIGHT} role="img" aria-label={`${title}. The numbers are in the table below.`}>
          {[0, top / 2, top].map((value) => (
            <g key={value}>
              <line x1={LEFT} x2={width} y1={y(value)} y2={y(value)} className="grid" />
              <text x={LEFT - 8} y={y(value) + 5} textAnchor="end">{value}</text>
            </g>
          ))}
          {buckets.map((bucket, i) => {
            let below = 0
            const x = LEFT + i * slot + 1
            return (
              <g key={bucket.start} opacity={hover === null || hover === i ? 1 : 0.45}>
                {series.map((s) => {
                  const value = s.value(bucket)
                  if (!value) return null
                  const from = y(below)
                  below += value
                  return <rect key={s.name} x={x} width={Math.max(1, Math.min(24, slot - 2))} y={y(below) + 1} height={Math.max(1, from - y(below) - 2)} rx="2" style={{ fill: s.color }} />
                })}
                <rect x={LEFT + i * slot} width={slot} y="0" height={HEIGHT - BOTTOM} fill="transparent" onPointerEnter={() => setHover(i)} />
              </g>
            )
          })}
          <text x={LEFT} y={HEIGHT - 5}>{timeLabel(buckets[0].start, step)}</text>
          <text x={width} y={HEIGHT - 5} textAnchor="end">Now</text>
        </svg>}
        {shown && (
          <div className="tip" style={{ left: Math.min(Math.max(0, LEFT + hover * slot - 70), width - 180) }}>
            <strong>{timeLabel(shown.start, step)}</strong>
            {series.filter((s) => s.value(shown)).map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name} {s.value(shown)}</span>)}
            {total(shown) === 0 && <span>{empty}</span>}
          </div>
        )}
      </div>
    </figure>
  )
}
