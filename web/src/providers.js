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
}

export const describe = (outcome) => outcomes[outcome] ?? outcome.replaceAll('_', ' ')
export const titleOf = (target) =>
  target === 'cache' ? 'Cache' : providers.find((p) => p.target === target)?.title ?? target.split('/').at(-1)
export const money = (usd) => (usd === 0 ? '$0' : `$${usd.toFixed(usd < 0.01 ? 6 : 2)}`)
