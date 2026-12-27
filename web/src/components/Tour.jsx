import { useEffect, useRef, useState } from 'react'
import { useGateway } from '../gateway'

const LONGEST_WAIT = 20000
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

const scenes = [
  { title: 'A normal day', text: 'The first model is asked, and it answers.', alpha: 'ok', requests: 1, time: 5500 },
  { title: 'The first model stops answering', text: 'The gateway waits a moment, then asks the second model too. The user still gets an answer.', alpha: 'hang', requests: 1, time: 7000 },
  { title: 'Thirty people arrive', text: 'The first model keeps failing, so its signal turns red. After that, nobody waits for it.', alpha: 'hang', requests: 30, time: 8500 },
  { title: 'The first model is repaired', text: 'One request goes first as a test. It arrives, and the line opens again.', alpha: 'ok', wait: 5500, requests: 1, time: 5500 },
]

export default function Tour({ send }) {
  const { status, changeMode } = useGateway()
  const [scene, setScene] = useState(-1)
  const active = useRef(false)

  useEffect(() => () => { active.current = false }, [])

  async function play() {
    active.current = true
    for (const [i, step] of scenes.entries()) {
      if (!active.current) break
      setScene(i)
      try {
        await changeMode('alpha', step.alpha)
      } catch {
        break // without the change the story would not be true
      }
      await pause(step.wait ?? 600)
      if (!active.current) break
      // On a slow connection the story waits for the answers, so that the text fits the trains.
      await Promise.race([send(step.requests), pause(LONGEST_WAIT)])
      await pause(step.time)
    }
    stop()
  }

  function stop() {
    if (!active.current) return
    active.current = false
    setScene(-1)
    changeMode('alpha', 'ok').catch(() => {})
  }

  if (scene < 0) {
    return (
      <div className="tour">
        <button className="primary" onClick={play} disabled={!status}>Play the 30-second tour</button>
        <span>See a provider fail and recover.</span>
      </div>
    )
  }
  return (
    <div className="tour playing" aria-live="polite">
      <div>
        <strong>{scenes[scene].title}</strong>
        <p>{scenes[scene].text}</p>
      </div>
      <button onClick={stop}>Stop the tour</button>
      <ol aria-hidden="true">{scenes.map((s, i) => <li key={s.title} className={i <= scene ? 'seen' : ''} />)}</ol>
    </div>
  )
}
