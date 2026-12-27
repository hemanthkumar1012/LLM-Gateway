const LONGEST_MS = 400
const SHORTEST_MS = 90
const CATCH_UP_MS = 2400

// On a slow connection many answers arrive in the same moment. This starts them one after another,
// closer together when many are waiting, so that the trains never fall far behind.
export default function spaced(wait = setTimeout) {
  const queue = []
  let busy = false

  function next() {
    const start = queue.shift()
    busy = Boolean(start)
    if (!start) return
    start()
    wait(next, Math.max(SHORTEST_MS, Math.min(LONGEST_MS, CATCH_UP_MS / (queue.length + 1))))
  }

  // Resolves when it is this train's turn.
  return () => new Promise((resolve) => {
    queue.push(resolve)
    if (!busy) next()
  })
}
