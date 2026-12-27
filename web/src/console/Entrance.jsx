import { useEffect, useState } from 'react'
import TrackMap from '../components/TrackMap'
import { post } from './api'
import { goToGoogle, useGoogle } from './google'

// Three small stories for the picture: a normal answer, a slow line, and a closed line.
const stories = [
  [['a', 'ok']],
  [['a', 'overtaken'], ['b', 'ok']],
  [['a', 'breaker_open'], ['b', 'http_503'], ['c', 'ok']],
].map((story) => story.map(([target, outcome]) => ({ target, outcome })))

function Picture() {
  const [runs, setRuns] = useState([{ number: 1, attempts: stories[0] }])
  useEffect(() => {
    const timer = setInterval(() => setRuns(([last]) => [{ number: last.number + 1, attempts: stories[last.number % 3] }]), 6500)
    return () => clearInterval(timer)
  }, [])
  const closed = runs[0].number % 3 === 0
  const stops = ['a', 'b', 'c'].map((target, i) => ({ target, color: `var(--line-${i + 1})`, breaker: i === 0 && closed ? 'open' : 'closed' }))
  return <TrackMap stops={stops} runs={runs} row={92} />
}

export default function Entrance({ onOpen, earlier, note }) {
  const google = useGoogle()
  const [form, setForm] = useState({ name: '', email: '', password: '' })
  const [fresh, setFresh] = useState(false) // true while somebody creates an account
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function open(path, body) {
    setBusy(true)
    setError('')
    try {
      onOpen(await post(path, body))
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  function turn(next) {
    setFresh(next)
    setError('')
    setForm({ ...form, password: '' })
  }

  function submit() {
    const { name, email, password } = form
    if (!fresh) return open('/login', { email, password })
    // Somebody who looked around first keeps that workspace.
    return open(earlier ? '/account' : '/register', { name, email, password })
  }

  async function withGoogle() {
    setBusy(true)
    setError('')
    try {
      await goToGoogle(fresh && earlier ? 'keep' : 'enter')
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <section className="page entrance">
      <div>
        <h1>{fresh ? 'Create an account for your own gateway' : 'Sign in to run your own gateway'}</h1>
        <p>
          Your workspace has three simulated providers and a route between them.
          Break them, send traffic, then connect real providers when you are ready.
        </p>
      </div>
      <form onSubmit={(e) => { e.preventDefault(); submit() }}>
        <div className="tabs" role="group" aria-label="Sign in or create an account">
          <button type="button" aria-pressed={!fresh} onClick={() => turn(false)}>Sign in</button>
          <button type="button" aria-pressed={fresh} onClick={() => turn(true)}>Create account</button>
        </div>
        {!error && note && <p className={note[0]} role="alert">{note[1]}</p>}
        {error && <p className="problem" role="alert">{error}</p>}
        {google && (
          <>
            <button type="button" className="primary" disabled={busy} onClick={withGoogle}>{fresh ? 'Sign up with Google' : 'Continue with Google'}</button>
            <p className="or">or with a password</p>
          </>
        )}
        {fresh && (
          <>
            <label htmlFor="name">Name</label>
            <input id="name" type="text" autoComplete="name" maxLength={60} required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </>
        )}
        <label htmlFor="email">E-mail address</label>
        <input id="email" type="email" autoComplete="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
        <label htmlFor="password">{fresh ? 'New password, at least 10 characters' : 'Password'}</label>
        <input id="password" key={String(fresh)} type="password" autoComplete={fresh ? 'new-password' : 'current-password'} required minLength={10} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
        {fresh && <p className="quiet small">There is no password reset by e-mail yet, so store it in a password manager.</p>}
        <button disabled={busy}>{busy ? 'Please wait' : fresh ? 'Create account' : 'Sign in'}</button>
        <p className="small">
          {fresh ? 'Already have an account?' : 'New here?'} <button type="button" className="link" onClick={() => turn(!fresh)}>{fresh ? 'Sign in' : 'Create an account'}</button>
        </p>
        <p className="quiet small">
          {earlier
            ? <button type="button" className="link" disabled={busy} onClick={() => onOpen(earlier)}>Go on without an account</button>
            : <>Only looking? <button type="button" className="link" disabled={busy} onClick={() => open('/guest')}>Try it without an account</button></>}
        </p>
      </form>
      <div className="picture"><Picture /></div>
    </section>
  )
}
