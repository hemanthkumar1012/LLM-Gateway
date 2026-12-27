import { useState } from 'react'
import { useNavigate } from 'react-router'
import { post, put, remove } from './api'
import { useWorkspace } from './Console'
import { goToGoogle, useGoogle } from './google'

export default function Settings() {
  const { workspace, setWorkspace } = useWorkspace()
  const navigate = useNavigate()
  const google = useGoogle()
  const [form, setForm] = useState({ name: workspace.name, keep_text: workspace.keep_text })
  const [account, setAccount] = useState({ email: '', password: '' })
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  async function act(work, done) {
    setError('')
    setMessage('')
    try {
      await work()
      setMessage(done)
    } catch (e) {
      setError(e.message)
    }
  }

  async function leave(path, method, question) {
    if (question && !window.confirm(question)) return
    await act(async () => {
      await method(path)
      setWorkspace(null)
      navigate('/console')
    }, '')
  }

  return (
    <>
      <h1>Settings</h1>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="settings-list">
        <form onSubmit={(e) => { e.preventDefault(); act(async () => setWorkspace(await put('/settings', form)), 'Settings saved.') }}>
          <h2>Workspace</h2>
          <label htmlFor="ws-name">Name</label>
          <input id="ws-name" type="text" required maxLength={40} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <label className="check"><input type="checkbox" checked={form.keep_text} onChange={(e) => setForm({ ...form, keep_text: e.target.checked })} /> Keep the text of requests for 30 days</label>
          <p className="quiet small">Useful for finding out why an answer was poor. If a key hides personal data, the text is kept with the data hidden. Switching this off deletes the text that was kept.</p>
          <button className="primary">Save settings</button>
        </form>

        {workspace.email
          ? (
            <div>
              <h2>Account</h2>
              <p>You are signed in as {workspace.email}.</p>
              {workspace.google && <p>Google is connected.</p>}
              {google && !workspace.google && <button onClick={() => act(() => goToGoogle('keep'), '')}>Connect Google</button>}
              <button onClick={() => leave('/logout', post)}>Sign out</button>
              <button className="danger" onClick={() => leave('/account', remove, 'Delete your account, and every workspace that only you are in? This cannot be undone.')}>Delete account</button>
            </div>
          )
          : (
            <form onSubmit={(e) => { e.preventDefault(); act(async () => setWorkspace(await post('/account', account)), 'Account added. You can now sign in from any browser.') }}>
              <h2>Keep this workspace</h2>
              {google && (
                <>
                  <button type="button" className="primary" onClick={() => act(() => goToGoogle('keep'), '')}>Keep it with Google</button>
                  <p className="or">or with a password</p>
                </>
              )}
              <label htmlFor="new-email">E-mail address</label>
              <input id="new-email" type="email" autoComplete="email" required value={account.email} onChange={(e) => setAccount({ ...account, email: e.target.value })} />
              <label htmlFor="new-password">New password, at least 10 characters</label>
              <input id="new-password" type="password" autoComplete="new-password" required minLength={10} value={account.password} onChange={(e) => setAccount({ ...account, password: e.target.value })} />
              <p className="quiet small">There is no password reset by e-mail yet, so store it in a password manager.</p>
              <button className="primary">Add account</button>
            </form>
          )}

        <div>
          <h2>Delete workspace</h2>
          <p>Removes its providers, keys, routes and history for good.</p>
          <button className="danger" onClick={() => leave('/workspace', remove, 'Delete this workspace and everything in it? This cannot be undone.')}>Delete workspace</button>
        </div>
      </div>
    </>
  )
}
