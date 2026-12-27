import { useEffect, useRef, useState } from 'react'
import Loading from '../components/Loading'
import { createYard } from './yard'

const aboveStations = [38, 9.6, -14]

// names: what is written on the stations   lines: [{ breaker, working }]   runs: [{ number, attempts: [{ line, outcome }] }]
export default function Yard({ names, lines, runs, place, resting, onArrive, onProblem, children }) {
  const canvas = useRef(null)
  const signs = useRef(null)
  const yard = useRef(null)
  const played = useRef(0)
  const arrived = useRef(onArrive)
  arrived.current = onArrive
  const wake = useRef(() => {})
  const rests = useRef(false)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const [view, labels] = [canvas.current, signs.current] // the last frame can come after React has emptied the refs
    let gone = false
    let close = () => {}
    let [width, labelsWidth, at] = [0, 0, '']
    const measure = () => { [width, labelsWidth] = [view.clientWidth, labels.offsetWidth] }
    createYard(view, names, {
      place: () => place.current,
      onSlow: () => { document.documentElement.dataset.calm = '' }, // glass without blur, see glass.css
      onArrive: (run) => arrived.current(run),
      onFrame: (project) => {
        const { x, y } = project(...aboveStations)
        if (!labelsWidth) measure()
        const next = `${Math.round(Math.min(width - labelsWidth - 24, x - labelsWidth / 3))}px calc(${Math.round(y)}px - 100%)`
        if (next !== at) labels.style.translate = at = next
      },
    }).then((scene) => {
      if (gone) return scene.dispose()
      yard.current = scene
      let sleep
      let inSight = true
      wake.current = () => {
        clearTimeout(sleep)
        if (!inSight) return scene.stop()
        scene.start()
        if (rests.current) sleep = setTimeout(scene.stop, 1800) // long enough for the camera to arrive
      }
      const theme = () => { scene.setTheme(document.documentElement.dataset.theme); wake.current() }
      theme()
      const themes = new MutationObserver(theme)
      themes.observe(document.documentElement, { attributeFilter: ['data-theme'] })
      const sizes = new ResizeObserver(() => { measure(); scene.resize(); wake.current() })
      sizes.observe(view)
      const sight = new IntersectionObserver(([entry]) => { inSight = entry.isIntersecting; wake.current() })
      sight.observe(view)
      close = () => {
        clearTimeout(sleep)
        wake.current = () => {}
        for (const watcher of [themes, sizes, sight]) watcher.disconnect()
        yard.current = null
        scene.dispose()
      }
      setReady(true)
    }).catch((problem) => {
      console.warn('The railway cannot be drawn here:', problem) // no WebGL on this device, or the pictures did not arrive
      if (!gone) onProblem()
    })
    return () => {
      gone = true
      close()
    }
  }, [])

  useEffect(() => yard.current?.setLines(lines), [lines, ready])
  useEffect(() => { rests.current = resting; wake.current() }, [resting, ready])
  useEffect(() => {
    if (!yard.current) return
    for (const run of runs) if (run.number > played.current) yard.current.send(run)
    played.current = runs.at(-1)?.number ?? played.current
  }, [runs, ready])

  return (
    <>
      {!ready && <Loading>Loading the railway</Loading>}
      <canvas ref={canvas} className={ready ? 'ready' : ''} role="img" aria-label="A railway yard. Trains are requests. They leave your app, pass the gateway and arrive at one of three providers." />
      <div className="signs" ref={signs} hidden={!ready}>{children}</div>
    </>
  )
}
