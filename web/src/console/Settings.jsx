import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { put, remove } from './api'
import { useSession } from '../session'
import { useWorkspace } from './Console'

export default function Settings() {
  const { workspace, setWorkspace } = useWorkspace()
  const navigate = useNavigate()
  const session = useSession()
  const [form, setForm] = useState({ name: workspace.name, keep_text: workspace.keep_text })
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
      session.leave()
      navigate('/', { replace: true })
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

        <div>
          <h2>Account</h2>
          <p>{workspace.email ? <>Your photo, contact details and sign-in are on the <Link to="/console/account">Account page</Link>.</> : 'You are looking around without an account.'}</p>
        </div>

        <div>
          <h2>Delete workspace</h2>
          <p>Removes its providers, keys, routes and history for good.</p>
          <button className="danger" onClick={() => leave('/workspace', remove, 'Delete this workspace and everything in it? This cannot be undone.')}>Delete workspace</button>
        </div>
      </div>
    </>
  )
}
