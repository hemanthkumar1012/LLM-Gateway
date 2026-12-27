import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { groups } from '../console/Console'

const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K'

// Jump anywhere with the keyboard.
export default function Palette({ pages, actions }) {
  const box = useRef(null)
  const navigate = useNavigate()
  const [text, setText] = useState('')
  const [index, setIndex] = useState(0)

  const account = { title: 'Account', where: 'Console', run: () => navigate('/console/account') }
  const all = [
    account,
    ...pages.map(([path, title]) => ({ title, where: 'Website', run: () => navigate(path) })),
    ...groups.flatMap(([, places]) => places.filter(([, title]) => title !== account.title).map(([path, title]) => ({ title, where: 'Console', run: () => navigate(path) }))),
    ...actions.map(([title, run]) => ({ title, where: 'Action', run })),
  ]
  const words = text.toLowerCase().split(/\s+/)
  const found = all.filter((x) => words.every((w) => `${x.title} ${x.where}`.toLowerCase().includes(w)))
  const active = Math.min(index, found.length - 1)

  function open() {
    setText('')
    setIndex(0)
    if (!box.current.open) box.current.showModal()
  }
  useEffect(() => {
    const press = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); open() }
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  }, [])

  function choose(item) {
    box.current.close()
    item?.run()
  }
  function press(e) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (step) { e.preventDefault(); setIndex((active + step + found.length) % found.length) }
    if (e.key === 'Enter') { e.preventDefault(); choose(found[active]) }
  }

  return (
    <>
      <button className="theme jump" onClick={open} aria-label="Jump to a page">Jump to <kbd>{shortcut}</kbd></button>
      <dialog className="palette" ref={box} aria-label="Jump to a page" onClick={(e) => { if (e.target === box.current) box.current.close() }}>
        <input autoFocus role="combobox" aria-expanded="true" aria-controls="places" aria-activedescendant={found[active] && `place-${active}`} aria-label="Search pages and actions"
          placeholder="Search pages and actions" value={text} onChange={(e) => { setText(e.target.value); setIndex(0) }} onKeyDown={press} />
        <ul id="places" role="listbox">
          {found.map((x, i) => (
            <li key={x.where + x.title} id={`place-${i}`} role="option" aria-selected={i === active} ref={i === active ? (el) => el?.scrollIntoView({ block: 'nearest' }) : null}
              onPointerMove={() => setIndex(i)} onClick={() => choose(x)}>{x.title}<span>{x.where}</span></li>
          ))}
        </ul>
        {!found.length && <p className="quiet">Nothing has this name.</p>}
      </dialog>
    </>
  )
}
