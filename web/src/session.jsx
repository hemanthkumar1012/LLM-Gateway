import { createContext, useContext, useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { get } from './console/api'
import Loading from './components/Loading'
import Entrance from './console/Entrance'
import { readGoogleNote, secondStepNeeded } from './console/google'

const Session = createContext(null)
export const useSession = () => useContext(Session)

const GUEST = 'without-account' // for this visit
const HINT = 'signed-in' // only says what to show while the server is asked; the cookie decides
const PATIENCE_MS = 2500
const RETURN = 'return-to' // the page to open after Google

export const rememberPlace = () => sessionStorage.setItem(RETURN, location.pathname)

// Who is here. Shared by the website, the console and the bar at the top.
export function SessionProvider({ children }) {
  const navigate = useNavigate()
  const [workspace, set] = useState(undefined) // undefined = not known yet, null = none
  const [guest, setGuest] = useState(() => sessionStorage.getItem(GUEST) === 'yes')
  const [hint, setHint] = useState(() => localStorage.getItem(HINT) === 'yes')
  const [waking, setWaking] = useState(false)
  const [note] = useState(readGoogleNote)
  const [second, setSecond] = useState(secondStepNeeded) // the first step went well, a code is still missing
  const [patient, setPatient] = useState(true)

  function setWorkspace(next) {
    set(next)
    if (typeof next === 'function' || (next === null && guest)) return
    const known = Boolean(next?.email)
    setHint(known)
    if (known) localStorage.setItem(HINT, 'yes')
    else localStorage.removeItem(HINT)
  }

  function leave() {
    sessionStorage.removeItem(GUEST)
    setGuest(false)
    localStorage.removeItem(HINT)
    setHint(false)
    set(null)
  }

  // After the code from the phone.
  function finish(found) {
    setWorkspace(found)
    setSecond(false)
    const place = sessionStorage.getItem(RETURN)
    sessionStorage.removeItem(RETURN)
    if (place) navigate(place, { replace: true })
  }

  function enterAsGuest() {
    sessionStorage.setItem(GUEST, 'yes')
    setGuest(true)
  }

  useEffect(() => {
    if (location.hash.startsWith('#google=')) history.replaceState(history.state, '', location.pathname) // a reload should not show it again
    let timer
    const look = () =>
      get('/me').then((found) => {
        setWorkspace(found)
        const place = sessionStorage.getItem(RETURN)
        sessionStorage.removeItem(RETURN)
        if (found.email && place && !note) navigate(place, { replace: true })
      }).catch((error) => {
        if (error.status === 401) return setWorkspace(null)
        setWaking(true)
        timer = setTimeout(look, 3000)
      })
    look()
    return () => clearTimeout(timer)
  }, [note])

  // Usually the server answers at once. If it sleeps, a visitor should not wait for it to see the sign-in page.
  useEffect(() => {
    const timer = setTimeout(() => setPatient(false), PATIENCE_MS)
    return () => clearTimeout(timer)
  }, [])

  const checking = workspace === undefined && patient
  const inside = Boolean(workspace?.email) || guest || (hint && workspace === undefined)
  return <Session value={{ workspace, setWorkspace, inside, checking, hint, guest, enterAsGuest, leave, waking, note, second, setSecond, finish }}>{children}</Session>
}

// These open without signing in: Google and new members need to read them first.
const open = ['/privacy', '/console/join']

export function Door({ children }) {
  const { inside, checking, second } = useSession()
  const { pathname } = useLocation()
  if ((inside && !second) || open.includes(pathname)) return children
  return checking && !second ? <div className="auth"><Loading>Opening LLM Gateway</Loading></div> : <Entrance />
}
