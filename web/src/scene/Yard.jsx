import { useEffect, useRef, useState } from 'react'
import Loading from '../components/Loading'
import { createYard } from './yard'

const aboveStations = [38, 9.6, -14]

// names: what is written on the stations   lines: [{ breaker, working }]   runs: [{ number, attempts: [{ line, outcome }] }]
export default function Yard({ names, lines, runs, chapter, onArrive, onProblem, children }) {
  const canvas = useRef(null)
  const signs = useRef(null)
  const yard = useRef(null)
  const played = useRef(0)
  const arrived = useRef(onArrive)
  arrived.current = onArrive
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const [view, labels] = [canvas.current, signs.current] // the last frame can come after React has emptied the refs
    let gone = false
    let close = () => {}
    createYard(view, names, {
      onArrive: (run) => arrived.current(run),
      onFrame: (project) => {
        const { x, y } = project(...aboveStations)
        const room = view.clientWidth - labels.offsetWidth - 24
        labels.style.translate = `${Math.min(room, x - labels.offsetWidth / 3)}px calc(${y}px - 100%)`
      },
    }).then((scene) => {
      if (gone) return scene.dispose()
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
      close = () => {
        window.removeEventListener('pointermove', move)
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
  useEffect(() => yard.current?.look(chapter), [chapter, ready])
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
