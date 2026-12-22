import { useEffect, useRef, useState } from 'react'

export default function useWidth(start = 700) {
  const box = useRef(null)
  const [width, setWidth] = useState(start)
  useEffect(() => {
    if (!box.current) return
    const watch = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    watch.observe(box.current)
    return () => watch.disconnect()
  }, [])
  return [box, width]
}
