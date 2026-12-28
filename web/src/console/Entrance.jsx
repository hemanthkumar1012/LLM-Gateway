import '@fontsource-variable/inter'
import { lazy, Suspense, useState } from 'react'
import { FcGoogle } from 'react-icons/fc'
import { FiEye, FiEyeOff } from 'react-icons/fi'
import { Link } from 'react-router'
import { post, useStarting } from './api'
import { rememberPlace, useSession } from '../session'
import Safe from '../components/Safe'
import CodeStep from './CodeStep'
import { goToGoogle, useGoogle } from './google'

const Lab = lazy(() => import('../scene/Lab'))

// Sign in and sign up. The menu and the footer of the site are hidden while this page is open, see styles.css.
export default function Entrance() {
  const { workspace: earlier, setWorkspace, note, second, setSecond, finish } = useSession() // earlier: built before there was an account
  const google = useGoogle()
  const starting = useStarting()
  const [fresh, setFresh] = useState(false) // true while somebody creates an account
  const [form, setForm] = useState({ name: '', email: '', password: '' })
  const [visible, setVisible] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')

  const type = (key) => (e) => setForm({ ...form, [key]: e.target.value })

  async function act(what, work) {
    setBusy(what)
    setError('')
    try {
      await work()
    } catch (e) {
      setError(e.message)
      setBusy('')
    }
  }

  const open = (what, path, body) => act(what, async () => {
    const found = await post(path, body)
    if (!found.second_step || found.id) return setWorkspace(found)
    setBusy('')
    setForm({ ...form, password: '' })
    setSecond(true)
  })

  function submit(e) {
    e.preventDefault()
    const { name, email, password } = form
    if (!fresh) open('form', '/login', { email, password })
    else open('form', earlier ? '/account' : '/register', { name, email, password }) // what was built before stays
  }

  function turn() {
    setFresh(!fresh)
    setError('')
    setVisible(false)
    setForm({ ...form, password: '' })
  }

  if (second) {
    return (
      <section className="auth">
        <Safe quiet><Suspense fallback={null}><Lab /></Suspense></Safe>
        <div className="auth-box">
          <img className="auth-logo" src="/icon.svg" alt="" width="44" height="44" />
          <CodeStep onDone={finish} onCancel={() => setSecond(false)} />
        </div>
      </section>
    )
  }

  const problem = error || (note?.[0] === 'problem' && note[1])

  return (
    <section className="auth">
      <Safe quiet><Suspense fallback={null}><Lab /></Suspense></Safe>
      <div className="auth-box">
        <img className="auth-logo" src="/icon.svg" alt="" width="44" height="44" />
        <h1>{fresh ? 'Create your account' : 'Sign in to LLM Gateway'}</h1>

        {problem && <p className="auth-error" role="alert">{problem}</p>}

        <form onSubmit={submit}>
          {fresh && (
            <>
              <label htmlFor="name">Full name</label>
              <input id="name" type="text" autoComplete="name" maxLength={60} required value={form.name} onChange={type('name')} />
            </>
          )}
          <label htmlFor="email">Email</label>
          <input id="email" type="email" autoComplete="email" placeholder="you@example.com" required value={form.email} onChange={type('email')} />
          <label htmlFor="password">Password</label>
          <div className="auth-password">
            <input id="password" key={String(fresh)} type={visible ? 'text' : 'password'} autoComplete={fresh ? 'new-password' : 'current-password'} required minLength={10} aria-describedby={fresh ? 'password-rule' : undefined} value={form.password} onChange={type('password')} />
            <button type="button" aria-label={visible ? 'Hide password' : 'Show password'} onClick={() => setVisible(!visible)}>{visible ? <FiEyeOff /> : <FiEye />}</button>
          </div>
          {fresh && <p className="auth-hint" id="password-rule">At least 10 characters. It cannot be reset by email yet, so keep it safe.</p>}
          <button className="auth-main" disabled={Boolean(busy)}>{busy === 'form' ? 'Please wait…' : fresh ? 'Create account' : 'Sign in'}</button>
        </form>

        {google && (
          <>
            <p className="auth-or">or</p>
            <button type="button" className="auth-other" disabled={Boolean(busy)} onClick={() => act('google', () => { if (!(fresh && earlier)) rememberPlace(); return goToGoogle(fresh && earlier ? 'keep' : 'enter') })}>
              <FcGoogle aria-hidden="true" /> Continue with Google
            </button>
          </>
        )}

        <p className="auth-switch">
          {fresh ? 'Already have an account?' : 'Don’t have an account?'} <button type="button" onClick={turn}>{fresh ? 'Sign in' : 'Sign up'}</button>
        </p>
      </div>

      {busy && starting && (
        <div className="auth-starting" role="status">
          <i aria-hidden="true" />
          <p><strong>Starting the server</strong> It sleeps when nobody visits, and needs about a minute. Stay here, you go in by itself.</p>
        </div>
      )}

      <aside className="auth-recruiter">
        <div>
          <h2>Are you a recruiter?</h2>
          <p>See the whole project without an account.</p>
        </div>
        <button type="button" disabled={Boolean(busy)} onClick={() => open('recruiter', '/recruiter')}>{busy === 'recruiter' ? (starting ? 'Starting…' : 'Opening…') : 'View the project'}</button>
      </aside>

      <div className="auth-foot">
        <Link to="/privacy">Privacy</Link>
        <a href="https://github.com/hemanthkumar1012/LLM-Gateway">GitHub</a>
      </div>
    </section>
  )
}
