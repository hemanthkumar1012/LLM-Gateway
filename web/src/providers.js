export const providers = [
  { name: 'alpha', target: 'sim-alpha/fast', title: 'Alpha', note: 'Best quality, highest price', color: 'var(--alpha)' },
  { name: 'beta', target: 'sim-beta/cheap', title: 'Beta', note: 'Good quality, low price', color: 'var(--beta)' },
  { name: 'gamma', target: 'sim-gamma/local', title: 'Gamma', note: 'Runs locally, free', color: 'var(--gamma)' },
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
export const titleOf = (target) =>
  target === 'cache' ? 'Cache' : providers.find((p) => p.target === target)?.title ?? target.replace(/^gemini\//, '').replace('/', ' ')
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
