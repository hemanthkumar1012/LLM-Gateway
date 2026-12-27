import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { useSession } from '../session'
import { post } from './api'
import { goToGoogle, useGoogle } from './google'
import CodeStep from './CodeStep'
import Loading from '../components/Loading'

// Opened from an invitation link. The token stands after the # of the address.
export default function Join() {
  const navigate = useNavigate()
  const { setWorkspace } = useSession()
  const google = useGoogle()
  const [token] = useState(() => location.hash.slice(1))
  const [invitation, setInvitation] = useState(null)
  const [form, setForm] = useState({ email: '', password: '' })
  const [isNew, setIsNew] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [second, setSecond] = useState(false)

  useEffect(() => { post('/invitation', { token }).then(setInvitation).catch((e) => setError(e.message)) }, [token])

  function enter(found) {
    setWorkspace(found)
    navigate('/console', { replace: true })
  }

  async function join(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const found = await post('/join', { token, ...form, new: isNew })
      if (found.id) return enter(found)
      setSecond(true)
      setBusy(false)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  async function withGoogle() {
    setBusy(true)
    setError('')
    try {
      await goToGoogle('join', token)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  if (second) return <section className="page join"><CodeStep onDone={enter} onCancel={() => setSecond(false)} /></section>

  return (
    <section className="page join">
      <h1>{invitation ? `Join ${invitation.workspace}` : 'Invitation'}</h1>
      {error && <p className="problem" role="alert">{error}</p>}
      {!invitation && !error && <Loading small>Opening your invitation</Loading>}
      {invitation && (
        <form onSubmit={join}>
          <p>You will join as {invitation.role}.</p>
          {google && (
            <>
              <button type="button" className="primary" disabled={busy} onClick={withGoogle}>Join with Google</button>
              <p className="or">or with a password</p>
            </>
          )}
          <div className="choices" role="group" aria-label="Account">
            <button type="button" aria-pressed={isNew} onClick={() => setIsNew(true)}>I am new here</button>
            <button type="button" aria-pressed={!isNew} onClick={() => setIsNew(false)}>I have an account</button>
          </div>
          <label htmlFor="join-email">E-mail address</label>
          <input id="join-email" type="email" autoComplete="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <label htmlFor="join-password">{isNew ? 'New password, at least 10 characters' : 'Password'}</label>
          <input id="join-password" type="password" autoComplete={isNew ? 'new-password' : 'current-password'} required minLength={10} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          <button className="primary" disabled={busy}>{isNew ? 'Create an account and join' : 'Sign in and join'}</button>
        </form>
      )}
    </section>
  )
}
