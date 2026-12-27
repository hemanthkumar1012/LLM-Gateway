import { useEffect, useRef, useState } from 'react'
import { post } from './api'

const SECONDS = 60

// Sends simple questions to a route for a minute. Only for simulated providers, which cost nothing.
export default function useTraffic(route, perSecond, onAnswer) {
  const [sent, setSent] = useState(0)
  const [left, setLeft] = useState(0)
  const timer = useRef(null)
  const waiting = useRef(0)

  function stop() {
    clearInterval(timer.current)
    setLeft(0)
  }

  function start() {
    const began = Date.now()
    setLeft(SECONDS)
    timer.current = setInterval(async () => {
      const remaining = SECONDS - Math.floor((Date.now() - began) / 1000)
      setLeft(remaining)
      if (remaining <= 0) return stop()
      if (waiting.current >= 12) return // a slow server should not get even more
      waiting.current += 1
      setSent((n) => n + 1)
      let attempts = [] // the request log and the charts show failures
      try {
        const answer = await post('/playground', { model: route, max_tokens: 100, messages: [{ role: 'user', content: 'Is my order on the way?' }] }, 30000)
        attempts = answer.gateway.attempts
      } catch {
        // the train stays in the gateway
      }
      waiting.current -= 1
      onAnswer?.(attempts)
    }, 1000 / perSecond)
  }

  useEffect(() => () => clearInterval(timer.current), [])

  return { sent, left, start, stop }
}
