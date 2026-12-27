import { useState } from 'react'
import useWidth from './useWidth'

// What is left of the error budget after each day or hour.
export default function BudgetLine({ line: days, step }) {
  const line = [{ at: days[0].at - step, left: 1, bad: 0, total: 0 }, ...days] // the full budget, before the first request
  const [box, width] = useWidth()
  const [at, setAt] = useState(null)
  const height = 210
  const pad = { left: 52, right: 14, top: 12, bottom: 28 }
  const low = Math.min(0, ...line.map((p) => p.left))
  const floor = low < 0 ? Math.max(low * 1.1, -0.6) : 0
  const x = (i) => pad.left + (line.length > 1 ? (i / (line.length - 1)) * (width - pad.left - pad.right) : (width - pad.left - pad.right) / 2)
  const y = (v) => pad.top + ((1 - Math.max(floor, v)) / (1 - floor)) * (height - pad.top - pad.bottom)
  const path = line.map((p, i) => `${i ? 'L' : 'M'}${x(i)} ${y(p.left)}`).join('')
  const name = (p) => new Date(p.at * 1000).toLocaleString([], step >= 86400 ? { day: 'numeric', month: 'short' } : { day: 'numeric', month: 'short', hour: '2-digit' })
  const shown = at !== null && line[at]
  return (
    <div className="plot" ref={box}>
      <svg width={width} height={height} role="img" aria-label={`Error budget left: ${Math.round(100 * line.at(-1).left)}%`}
        onPointerMove={(e) => {
          const px = e.clientX - e.currentTarget.getBoundingClientRect().left
          setAt(line.map((_, i) => [Math.abs(x(i) - px), i]).sort((a, b) => a[0] - b[0])[0][1])
        }} onPointerLeave={() => setAt(null)}>
        {[1, 0.5, 0].map((v) => <g key={v}><line className={v ? 'grid' : 'limit'} x1={pad.left} x2={width - pad.right} y1={y(v)} y2={y(v)} /><text x={pad.left - 8} y={y(v) + 4} textAnchor="end">{100 * v}%</text></g>)}
        <text x={x(0)} y={height - 6} textAnchor={line.length > 1 ? 'start' : 'middle'}>{name(line[0])}</text>
        {line.length > 1 && <text x={x(line.length - 1)} y={height - 6} textAnchor="end">{name(line.at(-1))}</text>}
        <path className="line" d={path} style={{ color: 'var(--accent)', strokeWidth: 3 }} />
        {line.length < 32 && line.map((p, i) => <circle key={p.at} className="dot" cx={x(i)} cy={y(p.left)} r={4.5} style={{ color: p.left <= 0 ? 'var(--red)' : 'var(--accent)' }} />)}
        {shown && <line className="crosshair" x1={x(at)} x2={x(at)} y1={pad.top} y2={height - pad.bottom} />}
      </svg>
      {shown && (
        <div className="tip" style={{ left: Math.min(x(at) + 12, width - 190) }}>
          <strong>{name(shown)}</strong><span>{Math.round(100 * shown.left)}% left</span><span>{shown.bad} bad of {shown.total}</span>
        </div>
      )}
    </div>
  )
}
