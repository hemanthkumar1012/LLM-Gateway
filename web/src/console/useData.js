import { useEffect, useRef, useState } from 'react'
import { get } from './api'

const RETRY_MS = 2000

function shown() {
  if (!document.hidden) return Promise.resolve()
  return new Promise((resolve) => document.addEventListener('visibilitychange', resolve, { once: true }))
}

// Loads a path, and loads it again every few seconds if asked. A page that has nothing to show yet
// keeps trying: the free server may be waking up, or the network may have lost one request.
export default function useData(path, every = 0) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const current = useRef(path)
  current.current = path

  // Returns false if it is worth trying again. A clear answer such as "not found" is not.
  async function reload() {
    try {
      const next = await get(path)
      if (current.current !== path) return true
      setData(next)
      setError('')
      return true
    } catch (e) {
      if (current.current === path) setError(e.message)
      return Boolean(e.status) && e.status !== 500 && e.status !== 503
    }
  }

  useEffect(() => {
    let timer
    let over = false
    const loop = async () => {
      await shown()
      if (over) return
      const done = await reload()
      if (over) return
      if (every) timer = setTimeout(loop, every)
      else if (!done) timer = setTimeout(loop, RETRY_MS)
    }
    loop()
    return () => {
      over = true
      clearTimeout(timer)
    }
  }, [path, every])

  return { data, error, reload, setData }
}
