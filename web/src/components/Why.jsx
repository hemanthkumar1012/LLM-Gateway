import { explain } from '../drills'
import Timetable from './Timetable'

export default function Why({ run }) {
  const steps = explain(run)
  const end = Math.max(0, ...run.attempts.map((a) => a.at + a.ms))
  return (
    <section className="why">
      <h2>Why did request {run.number} go this way?</h2>
      <div>
        <ol>
          {steps.map((s, i) => <li key={i} className={s.good ? 'good' : ''}><strong>{s.title}</strong><p>{s.text}</p></li>)}
          {!steps.length && <li><strong>It was refused before any provider was asked</strong><p>{run.error}</p></li>}
          {steps.length > 0 && !steps.some((s) => s.good) && !run.fromCache && <li><strong>Nobody could answer</strong><p>The user gets a clear error at once and does not wait for a timeout.</p></li>}
        </ol>
        {run.attempts.length > 0 && !run.fromCache && <Timetable request={{ attempts: run.attempts, ms: end }} />}
      </div>
    </section>
  )
}
