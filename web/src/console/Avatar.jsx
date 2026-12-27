import { useState } from 'react'

// A photo, or the first letters of the name if there is none.
export default function Avatar({ src, name, large = false }) {
  const [broken, setBroken] = useState('')
  const letters = name.split(/[\s@.]+/).filter(Boolean).slice(0, name.includes('@') ? 1 : 2).map((word) => word[0]).join('').toUpperCase()
  return (
    <span className={large ? 'avatar large-avatar' : 'avatar'} aria-hidden="true">
      {src && broken !== src ? <img src={src} alt="" onError={() => setBroken(src)} /> : letters}
    </span>
  )
}
