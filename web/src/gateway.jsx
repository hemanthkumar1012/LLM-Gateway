import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { getLearned, getProviderModes, getStatus, setProviderMode } from './api'

const PATIENCE = 4 // a slow network loses a request now and then, so one lost answer does not mean that the server is gone

const Gateway = createContext(null)
export const useGateway = () => useContext(Gateway)

// One place that knows the state of the server, shared by all pages.
export function GatewayProvider({ children }) {
  const [status, setStatus] = useState(null)
  const [learned, setLearned] = useState([])
  const [modes, setModes] = useState({})
  const connected = useRef(false)
  const lost = useRef(0)

  async function refresh() {
    try {
      const [nextStatus, nextLearned, simulator] = await Promise.all([getStatus(), getLearned(), getProviderModes()])
      setStatus(nextStatus)
      setLearned(nextLearned)
      setModes(Object.fromEntries(Object.entries(simulator).map(([name, s]) => [name, s.mode])))
      connected.current = true
      lost.current = 0
    } catch {
      lost.current += 1
      if (lost.current >= PATIENCE) setStatus(null)
      connected.current = false
    }
  }

  useEffect(() => {
    let timer
    const loop = async () => {
      if (!document.hidden) await refresh()
      timer = setTimeout(loop, connected.current ? 6000 : 3000)
    }
    loop()
    return () => clearTimeout(timer)
  }, [])

  async function changeMode(name, mode) {
    setModes((all) => ({ ...all, [name]: mode }))
    try {
      await setProviderMode(name, mode)
    } finally {
      await refresh()
    }
  }

  const hasGemini = Boolean(status?.routes.smart)
  return <Gateway value={{ status, learned, modes, hasGemini, refresh, changeMode }}>{children}</Gateway>
}
