export const dollars = (usd) => (usd === 0 ? '$0' : usd >= 1 ? `$${usd.toFixed(2)}` : `$${usd.toFixed(4)}`)

export function ago(seconds) {
  const passed = Math.max(0, Date.now() / 1000 - seconds)
  if (passed < 60) return 'just now'
  if (passed < 3600) return `${Math.floor(passed / 60)} min ago`
  if (passed < 86400) return `${Math.floor(passed / 3600)} h ago`
  return new Date(seconds * 1000).toLocaleDateString()
}

export const clock = (ms) => new Date(ms).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' })

const statuses = {
  ok: 'Answered',
  all_failed: 'No provider answered',
  overloaded: 'All lines were full',
  rate_limit_exceeded: 'Over the request limit',
  broken_output: 'No answer had the right form',
  budget_exceeded: 'Over the budget',
  bad_request: 'Provider refused the request',
  broke_mid_stream: 'Cut off midway',
  client_left: 'Your app stopped listening',
}
export const statusText = (status) => statuses[status] ?? status.replaceAll('_', ' ')
