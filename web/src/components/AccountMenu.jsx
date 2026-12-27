import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { FiLogOut, FiSettings, FiUser, FiUsers } from 'react-icons/fi'
import { post } from '../console/api'
import Avatar from '../console/Avatar'
import { useSession } from '../session'

const places = [
  ['/console/account', 'Your account', FiUser],
  ['/console/team', 'Team', FiUsers],
  ['/console/settings', 'Settings', FiSettings],
]

// The photo in the bar at the top, and the box that opens below it.
export default function AccountMenu() {
  const { workspace, leave } = useSession()
  const navigate = useNavigate()
  const { key } = useLocation()
  const box = useRef(null)
  const button = useRef(null)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { person, email } = workspace
  const name = person.name || email.split('@')[0]
  const photo = person.photo && `/api/account/photo?${person.photo}`

  useEffect(() => setOpen(false), [key]) // another page was opened
  useEffect(() => {
    if (!open) return
    setError('')
    const outside = (e) => { if (!box.current.contains(e.target)) setOpen(false) }
    const escape = (e) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      button.current.focus()
    }
    // focusin covers the Tab key: moving on to the page closes the box
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  async function signOut() {
    setBusy(true)
    setError('')
    try {
      await post('/logout')
      leave()
      navigate('/', { replace: true })
    } catch (e) {
      setError(e.status ? e.message : 'Could not sign out. Check your internet and try again.')
      setBusy(false)
    }
  }

  return (
    <div className="account-menu" ref={box}>
      <button ref={button} className="my-account" aria-label="Account menu" aria-expanded={open} aria-controls="account-box" onClick={() => setOpen(!open)}>
        <Avatar src={photo} name={person.name || email} />
      </button>
      {open && (
        <div className="account-box" id="account-box">
          <div className="account-who">
            <Avatar src={photo} name={person.name || email} />
            <p><b>{name}</b><small title={email}>{email}</small></p>
          </div>
          <ul>
            {places.map(([path, title, Icon]) => <li key={path}><Link to={path} onClick={() => setOpen(false)}><Icon aria-hidden="true" />{title}</Link></li>)}
          </ul>
          <button className="account-out" disabled={busy} onClick={signOut}><FiLogOut aria-hidden="true" />{busy ? 'Signing out' : 'Sign out'}</button>
          {error && <p className="account-error" role="alert">{error}</p>}
        </div>
      )}
    </div>
  )
}
