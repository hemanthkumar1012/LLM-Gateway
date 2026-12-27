// These work for a while or ask a provider before they answer.
const SLOW = /^\/designs\/|\/models$/

async function call(method, path, body, patience) {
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
