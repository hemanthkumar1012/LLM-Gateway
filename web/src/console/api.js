import { useEffect, useState } from 'react'

// These work for a while or ask a provider before they answer.
const SLOW = /^\/designs\/|\/models$/

// The free server falls asleep after a quarter of an hour without visitors and needs about a minute to start.
const FRESH_MS = 10 * 60000
const GIVE_UP_MS = 180000
let answeredAt = 0
let waiting = null // one wait for all buttons
const listeners = new Set()
const tell = (value) => listeners.forEach((listener) => listener(value))

// True while something waits for the server to start.
export function useStarting() {
  const [starting, setStarting] = useState(Boolean(waiting))
  useEffect(() => {
    listeners.add(setStarting)
    return () => listeners.delete(setStarting)
  }, [])
  return starting
}

// A change is sent only once the server answers, and only once: sent into a starting server, nobody could say
// whether it arrived.
function awake() {
  if (Date.now() - answeredAt < FRESH_MS) return
  waiting ??= (async () => {
    const began = Date.now()
    const notice = setTimeout(() => tell(true), 1500)
    try {
      while (true) {
        try {
          await call('GET', '/google', undefined, 12000)
          return
        } catch (error) {
          if (error.status) return // it answered, even if with a no
          if (Date.now() - began > GIVE_UP_MS) throw new Error('The server did not start. Check your connection and try again.')
          await new Promise((done) => setTimeout(done, 2000))
        }
      }
    } finally {
      clearTimeout(notice)
      waiting = null
      tell(false)
    }
  })()
  return waiting
}

async function call(method, path, body, patience) {
  if (method !== 'GET') await awake()
  const response = await fetch(`/api${path}`, {
    method,
    signal: patience && AbortSignal.timeout(patience),
    headers: { 'x-console': '1', ...(body && { 'content-type': 'application/json' }) },
    body: body && JSON.stringify(body),
  })
  let data
  try {
    data = await response.json()
  } catch {
    throw new Error('The server is still waking up. Try again in a moment.')
  }
  answeredAt = Date.now()
  if (!response.ok) {
    const error = new Error(data.error?.message ?? 'Something went wrong. Try again.')
    error.status = response.status
    throw error
  }
  return data
}

export const get = (path) => call('GET', path, undefined, SLOW.test(path) ? 60000 : 12000) // useData.js tries again
export const post = (path, body, patience) => call('POST', path, body, patience)
export const put = (path, body) => call('PUT', path, body)
export const remove = (path) => call('DELETE', path)

// One question in the playground. onText receives the answer as it grows.
export async function stream(body, onText, signal) {
  await awake()
  const started = performance.now()
  const response = await fetch('/api/playground', {
    method: 'POST',
    signal,
    headers: { 'x-console': '1', 'content-type': 'application/json' },
    body: JSON.stringify({ ...body, stream: true }),
  })
  if (!response.ok) {
    const { error } = await response.json()
    throw Object.assign(new Error(error.message), { attempts: error.attempts })
  }
  const result = { text: '', calls: [], attempts: [], masked: {}, firstMs: null }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    const events = buffer.split('\n\n')
    buffer = events.pop()
    for (const event of events) {
      const data = event.slice('data: '.length)
      if (data === '[DONE]') continue
      const chunk = JSON.parse(data)
      if (chunk.error) throw new Error(`${chunk.error.message}. Send the message again.`)
      result.id = chunk.id
      if (chunk.gateway) Object.assign(result, chunk.gateway)
      if (chunk.usage) result.tokens = chunk.usage.total_tokens
      result.calls.push(...(chunk.choices[0]?.delta?.tool_calls ?? []).map(({ index, ...c }) => c))
      if (result.calls.length) result.firstMs ??= Math.round(performance.now() - started)
      const text = chunk.choices[0]?.delta?.content
      if (text) {
        result.firstMs ??= Math.round(performance.now() - started)
        result.text += text
        onText(result.text)
      }
    }
  }
  return { ...result, ms: Math.round(performance.now() - started) }
}
