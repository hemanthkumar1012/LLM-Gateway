import { useEffect, useRef, useState } from 'react'
import { get } from './api'

// Loads a path, and loads it again every few seconds if asked.
export default function useData(path, every = 0) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const current = useRef(path)
  current.current = path

  async function reload() {
    try {
      const next = await get(path)
      if (current.current !== path) return
      setData(next)
      setError('')
    } catch (e) {
      if (current.current === path) setError(e.message)
    }
  }

  useEffect(() => {
    let timer
    const loop = async () => {
      if (!document.hidden) await reload()
      if (every) timer = setTimeout(loop, every)
    }
    loop()
    return () => clearTimeout(timer)
  }, [path, every])

  return { data, error, reload, setData }
}
