import { useState } from 'react'
import { encode } from 'uqr'
import { post } from './api'
import useData from './useData'

// Drawn here in the browser, so the secret goes to nobody else.
function QrCode({ text }) {
  const { data, size } = encode(text, { border: 2 })
  const path = data.flatMap((row, y) => row.map((dark, x) => (dark ? `M${x} ${y}h1v1h-1z` : ''))).join('')
  return (
    <svg className="qr" viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Code to scan with your authenticator app" shapeRendering="crispEdges">
      <rect width={size} height={size} fill="#fff" />
      <path d={path} fill="#000" />
    </svg>
  )
}

export default function TwoSteps() {
  const { data, setData } = useData('/account/second')
  const [setup, setSetup] = useState(null) // the secret, while it is being scanned
  const [codes, setCodes] = useState(null) // shown once
  const [leaving, setLeaving] = useState(false)
  const [code, setCode] = useState('')
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function act(work) {
    setBusy(true)
    setError('')
    try {
      await work()
      setCode('')
    } catch (e) {
      setError(e.message)
    }
    setBusy(false)
  }

  const start = () => act(async () => setSetup(await post('/account/second/start')))
  const confirm = () => act(async () => {
    const made = await post('/account/second/confirm', { code })
    setCodes(made.codes)
    setSetup(null)
    setData({ on: true, spare_codes: made.codes.length })
  })
  const switchOff = () => act(async () => {
    await post('/account/second/off', { code })
    setLeaving(false)
    setData({ on: false, spare_codes: 0 })
  })

  function cancel() {
    setSetup(null)
    setLeaving(false)
    setCode('')
    setError('')
  }

  async function copy() {
    await navigator.clipboard.writeText(codes.join('\n'))
    setCopied(true)
  }

  if (!data) return null

  const ask = (label, button, work, kind) => (
    <form className="second-form" onSubmit={(e) => { e.preventDefault(); work() }}>
      <label htmlFor="second-code">{label}</label>
      <div>
        <input id="second-code" className="code-field" type="text" autoComplete="one-time-code" autoCapitalize="none" spellCheck="false" required minLength={6} maxLength={14} value={code} onChange={(e) => setCode(e.target.value)} />
        <button className={kind} disabled={busy}>{busy ? 'Please wait' : button}</button>
        <button type="button" className="link" disabled={busy} onClick={cancel}>Cancel</button>
      </div>
    </form>
  )

  return (
    <section className="second">
      <h2>Two-step sign-in</h2>
      {codes ? (
        <>
          <p><strong>It is on.</strong> Save these ten spare codes now, they are shown only once. If you lose your phone, each of them lets you in one time. Without the phone and without a spare code, nobody can open your account again.</p>
          <ul className="spare-codes">{codes.map((c) => <li key={c}><code>{c}</code></li>)}</ul>
          <div className="actions">
            <button type="button" onClick={copy}>{copied ? 'Copied' : 'Copy the codes'}</button>
            <button type="button" className="primary" onClick={() => setCodes(null)}>I have saved them</button>
          </div>
        </>
      ) : setup ? (
        <div className="second-setup">
          <QrCode text={setup.address} />
          <div>
            <p>Scan this with an authenticator app, for example Google Authenticator or Microsoft Authenticator. On the phone itself, <a href={setup.address}>open it in the app</a>. If neither works, type this key into the app:</p>
            <p><code className="second-key">{setup.secret.match(/.{4}/g).join(' ')}</code></p>
            {ask('Then type the six digits that the app shows', 'Switch it on', confirm, 'primary')}
          </div>
        </div>
      ) : data.on ? (
        <>
          <p>It is on. Every sign-in asks for a code from your phone. You have {data.spare_codes} spare {data.spare_codes === 1 ? 'code' : 'codes'} left{data.spare_codes < 3 ? '; to get new ones, switch it off and on again' : ''}.</p>
          {leaving ? ask('Type a code from your phone, or a spare code', 'Switch it off', switchOff, 'danger') : <button type="button" onClick={() => setLeaving(true)}>Switch it off</button>}
        </>
      ) : (
        <>
          <p>After your password or Google, the site also asks for a code from your phone. Someone who learns your password still cannot use the AI keys you saved here.</p>
          <button type="button" className="primary" disabled={busy} onClick={start}>Set it up</button>
        </>
      )}
      {error && <p className="problem" role="alert">{error}</p>}
    </section>
  )
}
