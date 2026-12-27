import { useEffect, useRef, useState } from 'react'
import { createYard } from './yard'

const aboveStations = [44, 11, -14]

// lines: [{ breaker, working }]   runs: [{ number, attempts: [{ line, outcome }] }]
export default function Yard({ lines, runs, chapter, onArrive, onProblem, children }) {
  const canvas = useRef(null)
  const signs = useRef(null)
  const yard = useRef(null)
  const played = useRef(0)
  const arrived = useRef(onArrive)
  arrived.current = onArrive
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const [view, labels] = [canvas.current, signs.current] // the last frame can come after React has emptied the refs
    let scene
    try {
      scene = createYard(view, {
        onArrive: (run) => arrived.current(run),
        onFrame: (project) => {
          const { x, y } = project(...aboveStations)
          const room = view.clientWidth - labels.offsetWidth - 24
          labels.style.translate = `${Math.min(room, x - labels.offsetWidth / 3)}px calc(${y}px - 100%)`
        },
      })
    } catch {
      onProblem() // no WebGL on this device
      return
    }
    yard.current = scene
    const theme = () => scene.setTheme(document.documentElement.dataset.theme)
    theme()
    const themes = new MutationObserver(theme)
    themes.observe(document.documentElement, { attributeFilter: ['data-theme'] })
    const sizes = new ResizeObserver(() => scene.resize())
    sizes.observe(view)
    const sight = new IntersectionObserver(([entry]) => (entry.isIntersecting ? scene.start() : scene.stop()))
    sight.observe(view)
    const move = (e) => scene.point((e.clientX / window.innerWidth) * 2 - 1, (e.clientY / window.innerHeight) * 2 - 1)
    if (matchMedia('(hover: hover)').matches) window.addEventListener('pointermove', move)
    setReady(true)
    return () => {
      window.removeEventListener('pointermove', move)
      for (const watcher of [themes, sizes, sight]) watcher.disconnect()
      scene.dispose()
    }
  }, [])

  useEffect(() => yard.current?.setLines(lines), [lines, ready])
  useEffect(() => yard.current?.look(chapter), [chapter, ready])
  useEffect(() => {
    if (!yard.current) return
    for (const run of runs) if (run.number > played.current) yard.current.send(run)
    played.current = runs.at(-1)?.number ?? played.current
  }, [runs, ready])

  return (
    <>
      <canvas ref={canvas} role="img" aria-label="A railway yard. Trains are requests. They leave your app, pass the gateway and arrive at one of three providers." />
      <div className="signs" ref={signs}>{children}</div>
    </>
  )
}
