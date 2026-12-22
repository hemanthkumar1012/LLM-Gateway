// A round number at or above the largest value, that also halves cleanly.
export function niceTop(value) {
  const size = 10 ** Math.floor(Math.log10(value))
  return [1, 2, 4, 6, 8, 10].map((n) => n * size).find((n) => n >= value)
}

export const timeLabel = (seconds, step = 10) =>
  step >= 3600
    ? new Date(seconds * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit' })
    : new Date(seconds * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
