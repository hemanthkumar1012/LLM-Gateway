import { useState } from 'react'
import speed from '../../../bench/speed.json'

const FULL = 0.6 // the autoscaler adds copies above this share of a core
const SCRIPTS = 4 // open, breaker check, breaker report, close
const round = (v) => (v >= 100 ? Number(v.toPrecision(2)) : Math.round(v)).toLocaleString()

export default function Capacity() {
  const [power, setPower] = useState(2) // 10^power requests a second
  const [seconds, setSeconds] = useState(3)
  const rate = Number((10 ** power).toPrecision(2))
  const needed = Math.ceil((rate * speed.after.cpu_ms_per_request) / 1000 / FULL)
  const copies = Math.max(3, needed + 1)
  const open = rate * seconds
  return (
    <div className="capacity">
      <div>
        <label>Requests a second: <strong>{rate.toLocaleString()}</strong>
          <input type="range" min="0" max="4.3" step="0.05" value={power} onChange={(e) => setPower(Number(e.target.value))} />
        </label>
        <label>Seconds until an answer is complete: <strong>{seconds}</strong>
          <input type="range" min="1" max="30" value={seconds} onChange={(e) => setSeconds(Number(e.target.value))} />
        </label>
        <p className="quiet small">
          From the measured {speed.after.cpu_ms_per_request} ms of processor time for a request, with copies kept below {100 * FULL}% of a core.
          This is arithmetic, not a test at that size. Longer answers and streams cost more.
        </p>
      </div>
      <dl>
        <div><dt>gateway copies, one of which may be lost</dt><dd>{copies.toLocaleString()}</dd></div>
        <div><dt>answers being written at the same time, {round(open / copies)} on each copy</dt><dd>{round(open)}</dd></div>
        <div><dt>scripts a second in Redis, sent in groups</dt><dd>{round(rate * SCRIPTS)}</dd></div>
      </dl>
    </div>
  )
}
