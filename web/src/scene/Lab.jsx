import { useEffect, useRef, useState } from 'react'
import { createLab } from './lab'

export default function Lab() {
  const ref = useRef(null)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    const canvas = ref.current
    let lab
    let over = false
    let watchers = []
    // The names on the chips are drawn once, so the font has to be there first.
    document.fonts.load("600 92px 'Inter Variable'").catch(() => {}).then(() => {
      if (over) return
      try {
        lab = createLab(canvas)
      } catch {
        return // no WebGL on this device: the page stays plain
      }
      const still = matchMedia('(prefers-reduced-motion: reduce)').matches
      const theme = () => { lab.setTheme(document.documentElement.dataset.theme); if (still) lab.step(4) }
      const sizes = new ResizeObserver(() => { lab.resize(); if (still) lab.step(4) })
      const themes = new MutationObserver(theme)
      watchers = [sizes, themes]
      lab.setTheme(document.documentElement.dataset.theme)
      lab.resize()
      lab.step(3.2) // begins in the middle of the work
      sizes.observe(canvas)
      themes.observe(document.documentElement, { attributeFilter: ['data-theme'] })
      if (!still) lab.start()
      setReady(true)
    })
    return () => {
      over = true
      for (const w of watchers) w.disconnect()
      lab?.dispose()
    }
  }, [])
  return <div className={ready ? 'lab ready' : 'lab'} aria-hidden="true"><canvas ref={ref} /></div>
}
