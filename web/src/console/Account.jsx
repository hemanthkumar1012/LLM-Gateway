import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { post, put, remove } from './api'
import Avatar from './Avatar'
import { useWorkspace } from './Console'
import Contact from './Contact'
import { goToGoogle, useGoogle } from './google'
import CropPhoto from './CropPhoto'
import { openPhoto } from './photo'
import { useSession } from '../session'
import TwoSteps from './TwoSteps'
import useData from './useData'
import Loading from '../components/Loading'

const about = [
  ['name', 'Name', { autoComplete: 'name', maxLength: 60 }],
  ['headline', 'What you do', { maxLength: 80, placeholder: 'For example: Backend developer' }],
]
const contact = [
  ['phone', 'Phone', { type: 'tel', autoComplete: 'tel', maxLength: 24, placeholder: '+91 98765 43210' }],
  ['city', 'City', { autoComplete: 'address-level2', maxLength: 60 }],
  ['website', 'Website', { inputMode: 'url', autoComplete: 'url', maxLength: 200, placeholder: 'example.com' }],
  ['github', 'GitHub', { inputMode: 'url', maxLength: 200, placeholder: 'github.com/your-name' }],
  ['linkedin', 'LinkedIn', { inputMode: 'url', maxLength: 200, placeholder: 'linkedin.com/in/your-name' }],
]
const fields = [...about, ...contact].map(([key]) => key).concat('about')
const onlyFields = (account) => Object.fromEntries(fields.map((key) => [key, account[key]]))

export default function Account() {
  const { workspace } = useWorkspace()
  if (!workspace.email) {
    return (
      <>
        <h1>Account</h1>
        <p className="lead">Sign in to add your photo, your name and your contact details.</p>
        <Link className="button primary" to="/console/settings">Add an account to this workspace</Link>
      </>
    )
  }
  return <Page />
}

function Page() {
  const { workspace, setWorkspace } = useWorkspace()
  const navigate = useNavigate()
  const session = useSession()
  const google = useGoogle()
  const { data: account, setData: setAccount } = useData('/account')
  const [form, setForm] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const file = useRef(null)
  const [picture, setPicture] = useState(null) // the chosen file, while it is being adjusted

  useEffect(() => { if (account && !form) setForm(onlyFields(account)) }, [account, form])

  async function act(work, done = '') {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await work()
      setMessage(done)
    } catch (e) {
      setError(e.message)
    }
    setBusy(false)
  }

  // The menu shows the name and the photo too.
  function show(next) {
    setAccount(next)
    setWorkspace((w) => ({ ...w, person: { name: next.name, photo: next.photo } }))
  }

  const save = () => act(async () => {
    const next = await put('/account/profile', form)
    show(next)
    setForm(onlyFields(next))
  }, 'Your details are saved.')

  const choose = (chosen) => chosen && act(async () => setPicture(await openPhoto(chosen)))

  function closeCrop() {
    picture.close()
    setPicture(null)
    setError('')
  }

  const savePhoto = (image) => act(async () => {
    show(await put('/account/photo', { image }))
    closeCrop()
  }, 'Your photo is saved.')

  const leave = (path, method, question) => {
    if (question && !window.confirm(question)) return
    act(async () => {
      await method(path)
      session.leave()
      navigate('/', { replace: true })
    })
  }

  const connect = () => act(async () => {
    if (changed && !window.confirm('Your changes are not saved yet. Go to Google anyway?')) return
    await goToGoogle('keep')
  })

  if (!account || !form) return <Loading>Loading your account</Loading>

  const changed = fields.some((key) => form[key] !== account[key])
  const field = ([key, title, options]) => (
    <div key={key}>
      <label htmlFor={`my-${key}`}>{title}</label>
      <input id={`my-${key}`} type="text" {...options} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
    </div>
  )

  return (
    <>
      <h1>Account</h1>
      <p className="lead">Everything here is optional. The members of your workspaces can see it, other visitors cannot.</p>
      <div className="account">
        <aside className="card">
          <Avatar large src={account.photo && `/api/account/photo?${account.photo}`} name={form.name || account.email} />
          {picture && <CropPhoto picture={picture} busy={busy} error={error} onSave={savePhoto} onCancel={closeCrop} />}
          <div className="photo-actions">
            <input ref={file} type="file" accept="image/*" hidden onChange={(e) => { choose(e.target.files[0]); e.target.value = '' }} />
            <button type="button" className="small-button" disabled={busy} onClick={() => file.current.click()}>{account.photo ? 'Change photo' : 'Add a photo'}</button>
            {account.photo && <button type="button" className="link" disabled={busy} onClick={() => act(async () => show(await remove('/account/photo')), 'Your photo is removed.')}>Remove</button>}
          </div>
          <h2>{form.name || 'Your name'}</h2>
          <Contact details={form} email={account.email} />
          {form.about && <p className="words">{form.about}</p>}
        </aside>

        <form onSubmit={(e) => { e.preventDefault(); save() }}>
          <h2>About you</h2>
          {about.map(field)}
          <div>
            <label htmlFor="my-about">A few words</label>
            <textarea id="my-about" maxLength={300} value={form.about} onChange={(e) => setForm({ ...form, about: e.target.value })} />
          </div>
          <h2>Contact</h2>
          <div className="two">{contact.map(field)}</div>
          <div className="actions">
            <button className="primary" disabled={busy || !changed}>{busy ? 'Please wait' : 'Save details'}</button>
            {message && <span className="success" role="status">{message}</span>}
            {error && !picture && <span className="problem" role="alert">{error}</span>}
          </div>
        </form>
      </div>

      <h2>Sign-in</h2>
      <dl className="facts-list">
        <div><dt>E-mail address</dt><dd>{account.email}</dd></div>
        <div><dt>Google</dt><dd>{workspace.google ? 'Connected' : google ? <button className="link" disabled={busy} onClick={connect}>Connect Google</button> : 'Not connected'}</dd></div>
        <div><dt>Kind of account</dt><dd>{workspace.host ? <>Host, you run this site. <Link to="/host">See your customers</Link></> : 'Customer'}</dd></div>
        <div><dt>Your role here</dt><dd>{{ owner: 'Owner', editor: 'Editor', viewer: 'Viewer' }[workspace.role]}</dd></div>
        <div><dt>Account since</dt><dd>{new Date(account.since * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}</dd></div>
      </dl>
      <TwoSteps />
      <div className="actions sign-out">
        <button disabled={busy} onClick={() => leave('/logout', post)}>Sign out</button>
        <button className="danger" disabled={busy} onClick={() => leave('/account', remove, 'Delete your account, and every workspace that only you are in? This cannot be undone.')}>Delete account</button>
      </div>
    </>
  )
}
