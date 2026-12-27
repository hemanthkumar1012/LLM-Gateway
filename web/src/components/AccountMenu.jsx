import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { FiEye, FiLogOut, FiPieChart, FiSettings, FiUser, FiUsers } from 'react-icons/fi'
import { post } from '../console/api'
import Avatar from '../console/Avatar'
import { useSession } from '../session'
import useDrop from './useDrop'

const places = [
  ['/console/account', 'Your account', FiUser],
  ['/console/mine', 'Your usage', FiPieChart],
  ['/console/team', 'Your people', FiUsers],
  ['/console/settings', 'Settings', FiSettings],
]

const forUsers = [places[0], ['/console', 'Your usage', FiPieChart]]

// The photo in the bar at the top, and the box that opens below it.
export default function AccountMenu() {
  const { workspace, leave } = useSession()
  const navigate = useNavigate()
  const { open, setOpen, box, button } = useDrop()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { person, email } = workspace
  const name = person.name || email.split('@')[0]
  const photo = person.photo && `/api/account/photo?${person.photo}`

  useEffect(() => { if (open) setError('') }, [open])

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
    <div className="drop" ref={box}>
      <button ref={button} className="my-account" aria-label="Account menu" aria-expanded={open} aria-controls="account-box" onClick={() => setOpen(!open)}>
        <Avatar src={photo} name={person.name || email} />
      </button>
      {open && (
        <div className="drop-box account-box" id="account-box">
          <div className="account-who">
            <Avatar src={photo} name={person.name || email} />
            <p><b>{name}</b><small title={email}>{email}</small></p>
          </div>
          <ul>
            {[...(workspace.host ? [['/host', 'Your customers', FiEye]] : []), ...(workspace.role === 'user' ? forUsers : places)].map(([path, title, Icon]) => <li key={path}><Link to={path} onClick={() => setOpen(false)}><Icon aria-hidden="true" />{title}</Link></li>)}
          </ul>
          <button className="account-out" disabled={busy} onClick={signOut}><FiLogOut aria-hidden="true" />{busy ? 'Signing out' : 'Sign out'}</button>
          {error && <p className="account-error" role="alert">{error}</p>}
        </div>
      )}
    </div>
  )
}
