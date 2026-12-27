import { useState } from 'react'
import { post } from './api'

// The second step of signing in, after the password or Google.
export default function CodeStep({ onDone, onCancel }) {
  const [code, setCode] = useState('')
  const [spare, setSpare] = useState(false) // a spare code instead of the phone
  const [error, setError] = useState('')
  const [late, setLate] = useState(false) // only the first step can help now
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onDone(await post('/second', { code }))
    } catch (e) {
      setError(e.message)
      setLate(e.status === 410)
      setCode('')
      setBusy(false)
    }
  }

  function turn() {
    setSpare(!spare)
    setCode('')
    setError('')
  }

  return (
    <>
      <h1>{spare ? 'Use a spare code' : 'Enter the code from your phone'}</h1>
      <p className="auth-lead">{spare ? 'You saved ten of them when you switched on two-step sign-in. Each works once.' : 'Open your authenticator app and type the six digits for LLM Gateway.'}</p>
      {error && <p className="auth-error" role="alert">{error}</p>}
      {!late && (
        <form onSubmit={submit}>
          <label htmlFor="code">{spare ? 'Spare code' : 'Code'}</label>
          <input id="code" key={String(spare)} className="code-field" autoFocus required autoComplete="one-time-code" autoCapitalize="none" spellCheck="false" value={code} onChange={(e) => setCode(e.target.value)}
            {...(spare ? { type: 'text', minLength: 12, maxLength: 14, placeholder: 'abc234-def567' } : { type: 'text', inputMode: 'numeric', pattern: '[0-9]{3} ?[0-9]{3}', title: 'Six digits', maxLength: 7, placeholder: '000000' })} />
          <button className="auth-main" disabled={busy}>{busy ? 'Please wait…' : 'Sign in'}</button>
        </form>
      )}
      <p className="auth-switch">
        {!late && <><button type="button" onClick={turn}>{spare ? 'Use my phone' : 'I don’t have my phone'}</button> or </>}
        <button type="button" onClick={onCancel}>{late ? 'Sign in again' : 'go back'}</button>
      </p>
    </>
  )
}
