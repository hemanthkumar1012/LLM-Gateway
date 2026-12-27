import { useEffect, useState } from 'react'
import { get, post } from './api'

// The server sends the browser back with one of these words after the #.
const words = {
  connected: ['success', 'Google is connected. From now on you can sign in with it.'],
  cancelled: ['problem', 'Signing in with Google was cancelled.'],
  expired: ['problem', 'That took too long, or it was started in another tab. Try again.'],
  failed: ['problem', 'Google did not confirm the sign-in. Try again.'],
  unconfirmed: ['problem', 'Google has not confirmed the e-mail address of this account yet. Confirm it there first.'],
  password: ['problem', 'This address already has an account with a password. Sign in with the password, then connect Google on the Account page.'],
  taken: ['problem', 'This Google account belongs to another account here.'],
  other: ['problem', 'Another Google account is already connected to this account.'],
  paused: ['problem', 'Your access is paused. Ask the owner of your company, or the person who runs this site.'],
  invitation: ['problem', 'This invitation was already used or is too old. Ask for a new one.'],
}

export function readGoogleNote() {
  const word = location.hash.match(/^#google=(\w+)$/)?.[1]
  return words[word] ?? null
}

export const secondStepNeeded = () => location.hash === '#google=second'

export function useGoogle() {
  const [ready, setReady] = useState(false)
  useEffect(() => {
    let timer
    const look = () => get('/google').then((d) => setReady(d.google)).catch(() => { timer = setTimeout(look, 2000) })
    look()
    return () => clearTimeout(timer)
  }, [])
  return ready
}

export async function goToGoogle(purpose, invitation = '') {
  const { url } = await post('/google/start', { purpose, invitation })
  location.assign(url)
}
