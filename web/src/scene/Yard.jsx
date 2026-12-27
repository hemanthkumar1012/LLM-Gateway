import { useEffect, useRef, useState } from 'react'
import { aboveStations, signPlace } from './shot'
import { createYard } from './yard'

// It lies over a still picture of the same view and appears when it is ready to move.
// names: what is written on the stations   lines: [{ breaker, working }]   runs: [{ number, attempts: [{ line, outcome }] }]
export default function Yard({ names, lines, runs, place, resting, signs, onArrive, onReady, onProblem }) {
  const canvas = useRef(null)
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
        if (!labelsWidth) measure()
        const next = signPlace(project(...aboveStations), labelsWidth, width)
        if (next !== at) labels.style.translate = at = next
      },
    }).then(async (scene) => {
      scene.setTheme(document.documentElement.dataset.theme)
      await scene.warmUp()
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
      onReady()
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
    if (!played.current) played.current = Math.max(0, (runs.at(-1)?.number ?? 0) - 1) // what was answered during loading is over, except the last one
    for (const run of runs) if (run.number > played.current) yard.current.send(run)
    played.current = runs.at(-1)?.number ?? played.current
  }, [runs, ready])

  return (
    <canvas ref={canvas} className={ready ? 'ready' : ''} role="img" aria-label="A railway yard. Trains are requests. They leave your app, pass the gateway and arrive at one of three providers." />
  )
}
