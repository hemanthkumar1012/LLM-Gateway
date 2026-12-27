import { useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router'

// A box that opens below a button in the bar at the top.
// It closes on a click or a Tab outside, on Esc, and when another page opens.
export default function useDrop() {
  const { key } = useLocation()
  const box = useRef(null)
  const button = useRef(null)
  const [open, setOpen] = useState(false)

  useEffect(() => setOpen(false), [key])
  useEffect(() => {
    if (!open) return
    const outside = (e) => { if (!box.current.contains(e.target)) setOpen(false) }
    const escape = (e) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      button.current.focus()
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  return { open, setOpen, box, button }
}
