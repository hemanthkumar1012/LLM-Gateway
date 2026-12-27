import { useEffect, useState } from 'react'

const LONG_MS = 5000

// A turning circle in the middle, and below it what is being loaded.
export default function Loading({ children, small = false }) {
  const [long, setLong] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => setLong(true), LONG_MS)
    return () => clearTimeout(timer)
  }, [])
  return (
    <div className={small ? 'loading small-loading' : 'loading'} role="status">
      <i aria-hidden="true" />
      <p>{children}</p>
      {long && <small>The free server may be waking up. This can take a minute.</small>}
    </div>
  )
}
