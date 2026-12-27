// These keys are public on purpose. They open only the demo, and each has its own small limits.
export const demoKeys = { search: 'demo-search', support: 'demo-support', visitor: 'demo-visitor', admin: 'demo-admin' }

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

const read = (path) => fetch(path, { headers: headers(demoKeys.admin), signal: AbortSignal.timeout(20000) }).then(readJson)
const post = (path, key, body) =>
  fetch(path, { method: 'POST', headers: headers(key), body: JSON.stringify(body) }).then(readJson)

export const getStatus = () => read('/admin/status')
export const getLearned = () => read('/admin/learned')
export const getProviderModes = () => read('/admin/simulator')
export const getActivity = () => read('/admin/activity?minutes=5&step=10')
export const setProviderMode = (name, mode) => post(`/admin/simulator/${name}`, demoKeys.admin, { mode })
export const sendFeedback = (key, id, good) => post('/v1/feedback', key, { id, good })

export async function ask({ key, route, prompt, useCache, maxTokens }) {
  const started = performance.now()
  const response = await fetch('/v1/chat/completions', {
    method: 'POST',
    signal: AbortSignal.timeout(60000),
    headers: { ...headers(key), 'cache-control': useCache ? 'max-age=300' : 'no-cache' },
    body: JSON.stringify({ model: route, max_tokens: maxTokens, messages: [{ role: 'user', content: prompt }] }),
  }).catch(() => { throw new Error('The answer did not arrive. Check your connection and send it again.') })
  const data = await readJson(response)
  return {
    id: data.id,
    text: data.choices[0].message.content || 'The model used its whole answer limit before writing anything. Ask a shorter question.',
    attempts: data.gateway.attempts,
    masked: data.gateway.masked ?? {},
    cost: data.gateway.cost_usd,
    fromCache: data.gateway.attempts[0]?.target === 'cache',
    ms: Math.round(performance.now() - started),
  }
}

async function streamAgent(path, body, signal, onEvent) {
  const key = body.route === 'smart' ? demoKeys.visitor : demoKeys.search
  const response = await fetch(path, { method: 'POST', signal, headers: headers(key), body: JSON.stringify(body) })
  if (!response.ok) return readJson(response)

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += value
    const events = buffer.split('\n\n')
    buffer = events.pop()
    for (const event of events) if (event.startsWith('data: ')) onEvent(JSON.parse(event.slice('data: '.length)))
  }
}

export const messageAgent = (body, signal, onEvent) => streamAgent('/demo/agent', body, signal, onEvent)
export const answerAgent = (body, signal, onEvent) => streamAgent('/demo/agent/decision', body, signal, onEvent)
