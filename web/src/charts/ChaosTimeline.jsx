import { useState } from 'react'
import chaos from '../../../bench/chaos.json'
import useWidth from './useWidth'

const kinds = [['good', 'Answered', 'var(--chaos-good)'], ['slow', 'Answered after more than 1 s', 'var(--chaos-slow)'], ['retried', 'Answered on a second or third try', 'var(--chaos-again)'], ['failed', 'Lost', 'var(--chaos-lost)']]

// Each column is one second. The numbered bands show what was broken at that time.
export default function ChaosTimeline() {
  const [box, width] = useWidth(1000)
  const [at, setAt] = useState(null)
  const height = 250
  const top = 34
  const each = width / chaos.seconds
  const most = Math.max(...chaos.timeline.map((s) => kinds.reduce((n, [k]) => n + s[k], 0)))
  const tall = (n) => (n / most) * (height - top - 24)
  const second = at !== null && chaos.timeline[at]

  return (
    <div className="chaos">
      <ul className="legend">{kinds.map(([k, name, color]) => <li key={k}><i style={{ background: color }} />{name}</li>)}</ul>
      <div className="plot" ref={box}>
        <svg width={width} height={height} role="img" aria-label={`${chaos.all.answered_pct}% of ${chaos.all.requests} requests were answered while five things broke. The list below gives the details.`}
          onPointerMove={(e) => setAt(Math.min(chaos.seconds - 1, Math.max(0, Math.floor((e.clientX - e.currentTarget.getBoundingClientRect().left) / each))))} onPointerLeave={() => setAt(null)}>
          {chaos.faults.map((f, i) => (
            <g key={f.what}>
              <rect className="fault" x={f.from * each} y={0} width={Math.max(20, (f.to - f.from) * each)} height={height - 24} />
              <text className="fault-number" x={f.from * each + 6} y={19}>{i + 1}</text>
            </g>
          ))}
          {chaos.timeline.map((s) => {
            let y = height - 24
            return kinds.map(([k, , color]) => {
              if (!s[k]) return null
              y -= tall(s[k])
              return <rect key={k + s.at} x={s.at * each + 0.5} y={y} width={Math.max(1, each - 1.5)} height={tall(s[k])} style={{ fill: color }} opacity={at === null || at === s.at ? 1 : 0.55} />
            })
          })}
          {[0, 20, 40, 60, 80].map((t) => <text key={t} x={t * each + (t ? 0 : 1)} y={height - 5} textAnchor={t ? 'middle' : 'start'}>{t} s</text>)}
        </svg>
        {second && (
          <div className="tip" style={{ left: Math.min(at * each + 14, width - 230), width: 220, top: 40 }}>
            <strong>Second {at}</strong>
            {kinds.filter(([k]) => second[k]).map(([k, name, color]) => <span key={k}><i style={{ background: color }} />{name}: {second[k]}</span>)}
          </div>
        )}
      </div>
      <ol className="faults">
        {chaos.faults.map((f) => (
          <li key={f.what}><strong>{f.what}</strong><span>{f.answered_pct}% answered, {f.first_try_pct}% on the first try</span></li>
        ))}
      </ol>
    </div>
  )
}
