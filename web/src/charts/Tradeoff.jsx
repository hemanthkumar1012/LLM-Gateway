import { useState } from 'react'
import useWidth from './useWidth'

const nice = (max, min = 0) => {
  const step = 10 ** Math.floor(Math.log10(max - min || 1))
  const by = [0.2, 0.5, 1, 2, 5].map((n) => n * step).find((n) => (max - min) / n <= 5)
  const first = Math.ceil(min / by)
  return Array.from({ length: Math.floor(max / by) - first + 1 }, (_, i) => (first + i) * by)
}
const usd = (v) => (v === 0 ? '$0' : `$${v >= 0.1 ? v.toFixed(2) : Number(v.toPrecision(2))}`)

// Every dot is one design. Left is cheaper, down is faster.
export default function Tradeoff({ designs, limit, current, best, chosen, label, onChoose }) {
  const [box, width] = useWidth()
  const [hover, setHover] = useState(null)
  const height = width < 560 ? 320 : 400
  const pad = { left: 62, right: 18, top: 16, bottom: 46 }
  const known = designs.filter((d) => d.p95 !== null)
  const maxX = Math.max(...known.map((d) => d.usd_per_1000), 1e-6) * 1.06
  // The axis starts near the fastest design, because positions are compared here, not lengths.
  const minY = Math.floor(Math.min(...known.map((d) => d.p95)) * 0.85)
  const maxY = Math.max(...known.map((d) => d.p95)) * 1.06
  const x = (v) => pad.left + (v / maxX) * (width - pad.left - pad.right)
  const y = (v) => height - pad.bottom - ((Math.max(minY, v) - minY) / (maxY - minY)) * (height - pad.top - pad.bottom)

  // The edge of what is possible: no other passing design is both cheaper and faster.
  const edge = []
  for (const d of known.filter((d) => d.passes).sort((a, b) => a.usd_per_1000 - b.usd_per_1000 || a.p95 - b.p95)) {
    if (!edge.length || d.p95 < edge.at(-1).p95) edge.push(d)
  }
  const steps = edge.map((d, i) => `${i ? `H${x(d.usd_per_1000)}V` : `M${x(d.usd_per_1000)} `}${y(d.p95)}`).join('')

  function nearest(event) {
    const { left, top } = event.currentTarget.getBoundingClientRect()
    const [px, py] = [event.clientX - left, event.clientY - top]
    const [d, away] = known.map((d) => [d, Math.hypot(x(d.usd_per_1000) - px, y(d.p95) - py)]).sort((a, b) => a[1] - b[1])[0] ?? []
    return away < 36 ? d : null
  }
  const marks = [[current, 'Now'], [best !== current && best, 'Best fit'], [chosen !== current && chosen !== best && chosen, 'Chosen']].filter(([d]) => d && d.p95 !== null)

  return (
    <div className="plot tradeoff" ref={box}>
      <svg width={width} height={height} role="img" aria-label={`Cost and speed of ${known.length} designs. The table below has the same numbers.`}
        onPointerMove={(e) => setHover(nearest(e))} onPointerLeave={() => setHover(null)} onClick={(e) => { const d = nearest(e); if (d) onChoose(d) }}>
        {nice(maxY, minY).map((v) => <g key={v}><line className="grid" x1={pad.left} x2={width - pad.right} y1={y(v)} y2={y(v)} /><text x={pad.left - 8} y={y(v) + 4} textAnchor="end">{v}</text></g>)}
        {nice(maxX).map((v) => <text key={v} x={x(v)} y={height - pad.bottom + 20} textAnchor="middle">{usd(v)}</text>)}
        <text x={width - pad.right} y={height - 6} textAnchor="end">Cost of 1,000 requests</text>
        <text x={4} y={12}>ms, slowest 5%</text>
        {limit < Math.max(...known.map((d) => d.p95)) && <><rect className="too-slow" x={pad.left} y={pad.top} width={width - pad.left - pad.right} height={Math.max(0, y(limit) - pad.top)} /><line className="limit" x1={pad.left} x2={width - pad.right} y1={y(limit)} y2={y(limit)} /></>}
        {steps && <path className="edge" d={steps} />}
        {known.map((d) => <circle key={d.id} className={d.passes ? 'design passes' : 'design'} cx={x(d.usd_per_1000)} cy={y(d.p95)} r={5} />)}
        {hover && <circle className="ring" cx={x(hover.usd_per_1000)} cy={y(hover.p95)} r={9} />}
        {marks.map(([d, name]) => {
          const right = x(d.usd_per_1000) > width - 110
          return (
            <g key={name} className={`marked ${name === 'Best fit' ? 'best' : ''}`}>
              <circle cx={x(d.usd_per_1000)} cy={y(d.p95)} r={8} />
              <text x={x(d.usd_per_1000) + (right ? -14 : 14)} y={y(d.p95) - 10} textAnchor={right ? 'end' : 'start'}>{name}</text>
            </g>
          )
        })}
      </svg>
      {hover && (
        <div className="tip" style={{ left: Math.min(Math.max(0, x(hover.usd_per_1000) + 14), width - 215), top: Math.min(y(hover.p95) + 12, height - 120), width: 210 }}>
          <strong>{label(hover)}</strong>
          <span>{usd(hover.usd_per_1000)} for 1,000</span>
          <span>{Math.round(hover.p95)} ms for the slowest 5%</span>
          <span>{(100 * hover.good).toFixed(1)}% good requests</span>
        </div>
      )}
    </div>
  )
}
