// Stand-ins on the gateway's own server. They have the name and the price of a real model, but no real model is
// asked, so every place that shows them also says "simulated".
export const providers = [
  { name: 'alpha', target: 'sim-alpha/fast', maker: 'Gemini', model: '3.8 Flash', title: 'Gemini 3.8 Flash', note: 'Simulated, best quality, highest price', color: 'var(--alpha)' },
  { name: 'beta', target: 'sim-beta/cheap', maker: 'Gemini', model: '3.5 Flash-Lite', title: 'Gemini 3.5 Flash-Lite', note: 'Simulated, good quality, low price', color: 'var(--beta)' },
  { name: 'gamma', target: 'sim-gamma/local', maker: 'Llama', model: '3.2', title: 'Llama 3.2', note: 'Simulated, runs locally, free', color: 'var(--gamma)' },
]

export const modes = [
  ['ok', 'Working'],
  ['error', 'Down'],
  ['hang', 'No answer'],
  ['slow', 'Slow by 1.5 s'],
  ['ratelimit', 'Rate limited'],
]

const outcomes = {
  ok: 'answered',
  overtaken: 'too slow',
  still_checking: 'still being checked',
  cancelled: 'not needed',
  breaker_open: 'line closed',
  busy: 'full',
  timeout: 'no answer',
  rate_limited: 'rate limited',
  http_503: 'down',
  broken_output: 'broken answer',
  refused_request: 'cannot do this',
}

export const describe = (outcome) => outcomes[outcome] ?? outcome.replaceAll('_', ' ')
const simulatedTitle = (target) => {
  const found = providers.find((p) => p.target === target)
  return found && `${found.title} (simulated)`
}
export const titleOf = (target) =>
  target === 'cache' ? 'Cache' : simulatedTitle(target) ?? target.replace(/^gemini\//, '').replace('/simulated', ' (simulated)').replace('/', ' ')
export const money = (usd) => (usd === 0 ? '$0' : `$${usd.toFixed(usd < 0.01 ? 6 : 2)}`)
export const lineState = { closed: 'Line open', half_open: 'Testing the line', open: 'Line closed' }

// A line keeps its colour when the route is reordered: the colour belongs to the provider,
// and a second model of the same provider takes the next free one.
export function lineColors(targets, known) {
  const place = (t) => Math.max(0, known.findIndex((p) => p.id === t.provider_id))
  const order = targets.map((_, i) => i).sort((a, b) => place(targets[a]) - place(targets[b]) || targets[a].model.localeCompare(targets[b].model))
  const taken = new Set()
  const colors = []
  for (const i of order) {
    let n = place(targets[i]) % 8
    while (taken.has(n) && taken.size < 8) n = (n + 1) % 8
    taken.add(n)
    colors[i] = `var(--line-${n + 1})`
  }
  return colors
}
