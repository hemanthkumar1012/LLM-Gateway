// These keys are public on purpose. They only open the demo, which has no real AI provider behind it.
export const demoKeys = { search: 'demo-search', support: 'demo-support', admin: 'demo-admin' }

const headers = (key) => ({ authorization: `Bearer ${key}`, 'content-type': 'application/json' })

async function readJson(response) {
  let data
  try {
    data = await response.json()
  } catch {
    throw new Error('The server is still waking up. Try again in a moment.')
  }
  if (!response.ok) {
    const error = new Error(data.error?.message ?? 'The gateway refused the request.')
    error.attempts = data.error?.attempts
    throw error
  }
  return data
}

export const getStatus = () => fetch('/admin/status', { headers: headers(demoKeys.admin) }).then(readJson)
export const getLearned = () => fetch('/admin/learned', { headers: headers(demoKeys.admin) }).then(readJson)
export const getProviderModes = () => fetch('/admin/simulator', { headers: headers(demoKeys.admin) }).then(readJson)

export const setProviderMode = (name, mode) =>
  fetch(`/admin/simulator/${name}`, {
    method: 'POST',
    headers: headers(demoKeys.admin),
    body: JSON.stringify({ mode }),
  }).then(readJson)

export const sendFeedback = (key, id, good) =>
  fetch('/v1/feedback', { method: 'POST', headers: headers(key), body: JSON.stringify({ id, good }) }).then(readJson)

export async function ask({ key, route, prompt, useCache }) {
  const started = performance.now()
  const response = await fetch('/v1/chat/completions', {
    method: 'POST',
    headers: { ...headers(key), 'cache-control': useCache ? 'max-age=300' : 'no-cache' },
    body: JSON.stringify({ model: route, messages: [{ role: 'user', content: prompt }] }),
  })
  const data = await readJson(response)
  return {
    id: data.id,
    text: data.choices[0].message.content,
    attempts: data.gateway.attempts,
    masked: data.gateway.masked ?? {},
    cost: data.gateway.cost_usd,
    ms: Math.round(performance.now() - started),
  }
}

export async function runAgent({ complaint, breakProvider, signal }, onEvent) {
  const response = await fetch('/demo/agent', {
    method: 'POST',
    signal,
    headers: headers(demoKeys.search),
    body: JSON.stringify({ complaint, route: 'demo', break_provider: breakProvider }),
  })
  if (!response.ok) return readJson(response)

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += value
    const events = buffer.split('\n\n')
    buffer = events.pop()
    for (const event of events) onEvent(JSON.parse(event.slice('data: '.length)))
  }
}
