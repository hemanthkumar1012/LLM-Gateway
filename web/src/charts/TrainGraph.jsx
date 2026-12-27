import { asked, waited, winner } from '../drills'
import { describe, providers, titleOf } from '../providers'
import useWidth from './useWidth'

const TOP = 26
const ROW = 58
const rowOf = (target) => TOP + ROW * (1 + providers.findIndex((p) => p.target === target))
// A call that was no longer needed is not a failure, so it gets no cross.
const SPARE = ['cancelled', 'still_checking']
const color = (target) => providers.find((p) => p.target === target)?.color ?? 'var(--late)'

// The diagram that railways plan with: time runs to the right, places are the rows, and every line is
// one call on its way. A slow call leans, a quick one stands upright.
// runs: [{ t, attempts }] with t in ms from the left edge
export default function TrainGraph({ runs, span, rightLabel }) {
  const [box, width] = useWidth(900)
  const small = width < 640
  const rows = ['Gateway', ...providers.map((p) => (small && p.maker === 'Gemini' ? p.model : p.title))]
  const left = small ? 104 : 172
  const x = (ms) => left + (Math.min(ms, span) / span) * (width - left - 12)
  const height = TOP + ROW * 3 + 34
  const lost = runs.filter((r) => !winner(r)).length
  const step = [500, 1000, 2000, 5000, 10000, 15000].find((s) => span / s <= 7) ?? 20000
  const ticks = Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => i * step)

  return (
    <div className="train-graph" ref={box}>
      <svg width={width} height={height} role="img" aria-label={`Graph of ${runs.length} requests. ${runs.length - lost} were answered, ${lost} were not.`}>
        {ticks.map((t) => <g key={t}><line className="grid" x1={x(t)} x2={x(t)} y1={TOP - 8} y2={TOP + ROW * 3 + 8} />{!rightLabel && <text x={x(t)} y={height - 6} textAnchor={t ? 'middle' : 'start'}>{t / 1000} s</text>}</g>)}
        {rightLabel && <><text x={left} y={height - 6}>{Math.round(span / 1000)} s ago</text><text x={width - 12} y={height - 6} textAnchor="end">{rightLabel}</text></>}
        {rows.map((name, i) => (
          <g key={name}>
            <line className="place" x1={left} x2={width - 12} y1={TOP + ROW * i} y2={TOP + ROW * i} style={i ? { stroke: providers[i - 1].color } : undefined} />
            <text className="place-name" x="0" y={TOP + ROW * i + 5}>{name}</text>
          </g>
        ))}
        {runs.map((run, i) => (
          <g key={run.number ?? i} className="trip">
            <title>{`${run.attempts.map((a) => `${titleOf(a.target)} ${describe(a.outcome)}`).join(', ') || 'Refused'}. ${waited(run)} ms`}</title>
            {run.attempts.filter((a) => asked(a) && rowOf(a.target) > TOP).map((a, j) => {
              const good = a.outcome === 'ok'
              const spare = SPARE.includes(a.outcome)
              const end = x(run.t + a.at + a.ms)
              return (
                <g key={j} style={{ color: good ? color(a.target) : spare ? 'var(--late)' : 'var(--red)' }}>
                  <line className={good ? 'call' : spare ? 'call spare' : 'call failed'} x1={x(run.t + a.at)} y1={TOP} x2={Math.max(end, x(run.t + a.at) + 1)} y2={rowOf(a.target)} />
                  {good ? <circle cx={end} cy={rowOf(a.target)} r="4" /> : spare ? <circle className="spare" cx={end} cy={rowOf(a.target)} r="3" /> : <path d={`M${end - 4} ${rowOf(a.target) - 4}l8 8m0 -8l-8 8`} />}
                </g>
              )
            })}
            {!winner(run) && <circle className="lost" cx={x(run.t)} cy={TOP} r="5" />}
          </g>
        ))}
      </svg>
    </div>
  )
}
