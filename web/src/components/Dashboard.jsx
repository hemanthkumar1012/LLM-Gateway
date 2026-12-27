import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { Link, useLocation, useNavigate } from 'react-router'
import {
  FiActivity, FiBarChart2, FiBell, FiCheckCircle, FiClock, FiCpu, FiGitBranch, FiGrid, FiHelpCircle, FiHome, FiKey, FiLayers,
  FiList, FiMap, FiMonitor, FiMoon, FiPenTool, FiPlay, FiRotateCcw, FiSearch, FiServer, FiSettings, FiShield, FiSun, FiTool, FiUser, FiUsers,
} from 'react-icons/fi'
import { groups } from '../console/Console'
import useDrop from './useDrop'

const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K'

const icons = {
  '/': FiHome, '/architecture': FiLayers, '/live': FiMap, '/agent': FiCpu, '/monitor': FiMonitor, '/results': FiCheckCircle, '/how': FiHelpCircle, '/privacy': FiShield,
  '/console': FiBarChart2, '/console/reliability': FiActivity, '/console/requests': FiList, '/console/alerts': FiBell,
  '/console/design': FiPenTool, '/console/engineer': FiTool, '/console/replays': FiRotateCcw, '/console/playground': FiPlay,
  '/console/routes': FiGitBranch, '/console/providers': FiServer, '/console/keys': FiKey,
  '/console/account': FiUser, '/console/team': FiUsers, '/console/activity': FiClock, '/console/settings': FiSettings,
}

const consolePages = groups.flatMap(([, places]) => places)
const isAccount = ([path]) => path === '/console/account'
const own = [...consolePages.filter(isAccount), ...consolePages.filter((page) => !isAccount(page))] // the account comes first

// The tile above, below or beside the one that has the focus.
function neighbour(tiles, from, key) {
  const index = tiles.indexOf(from)
  if (key === 'ArrowRight') return tiles[index + 1]
  if (key === 'ArrowLeft') return tiles[index - 1]
  const here = from.getBoundingClientRect()
  const down = key === 'ArrowDown'
  const rows = tiles.map((tile) => [tile, tile.getBoundingClientRect()]).filter(([, r]) => (down ? r.top >= here.bottom : r.bottom <= here.top))
  const distance = ([, r]) => Math.abs(r.top - here.top) * 1000 + Math.abs(r.left - here.left) // the nearest row, then the nearest column
  return rows.sort((a, b) => distance(a) - distance(b))[0]?.[0]
}

// Every page of the website and the console in one box, with a search.
export default function Dashboard({ pages, dark, toggleTheme }) {
  const { open, setOpen, box, button } = useDrop()
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const input = useRef(null)
  const byKeyboard = useRef(false)
  const [text, setText] = useState('')

  const words = text.toLowerCase().split(/\s+/)
  const matches = (title, where) => words.every((word) => `${title} ${where}`.toLowerCase().includes(word))
  const sections = [['Your console', own], ['Website', pages]]
    .map(([name, places]) => [name, places.filter(([, title]) => matches(title, name))])
    .filter(([, places]) => places.length)
  const theme = dark ? 'Light mode' : 'Dark mode'
  const showTheme = text.trim() && matches(theme, 'theme')
  const first = text.trim() ? sections[0]?.[1][0][0] : null // Enter opens this one

  useEffect(() => {
    const press = (e) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== 'k') return
      if (!button.current.offsetParent) return // the bar is hidden on the sign-in page
      e.preventDefault()
      byKeyboard.current = true
      flushSync(() => setOpen(true)) // now, so that the next letter already lands in the search
      input.current.focus()
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  }, [])

  useLayoutEffect(() => {
    if (!open) return setText('')
    // On a phone the focus would open the keyboard over the tiles.
    if (byKeyboard.current || window.matchMedia('(hover: hover)').matches) input.current.focus()
    byKeyboard.current = false
  }, [open])

  function changeTheme() {
    setOpen(false)
    toggleTheme()
  }

  function search(e) {
    e.preventDefault()
    if (first) {
      setOpen(false)
      navigate(first)
    } else if (showTheme) changeTheme()
  }

  function move(e) {
    if (!e.key.startsWith('Arrow')) return
    const tiles = [...box.current.querySelectorAll('.tile')]
    const inSearch = e.target === input.current
    if (inSearch && e.key !== 'ArrowDown') return // the others move the cursor in the text
    e.preventDefault()
    const next = inSearch ? tiles[0] : neighbour(tiles, e.target, e.key)
    if (next) next.focus()
    else if (e.key === 'ArrowUp') input.current.focus()
  }

  return (
    <div className="drop" ref={box}>
      <button ref={button} className="theme dash" aria-label="Dashboard" title="All pages" aria-expanded={open} aria-controls="dash-box" onClick={() => setOpen(!open)}>
        <FiGrid aria-hidden="true" /><span>Dashboard</span>
      </button>
      {open && (
        <div className="drop-box dash-box" id="dash-box" onKeyDown={move}>
          <form role="search" onSubmit={search}>
            <FiSearch aria-hidden="true" />
            <input ref={input} type="text" aria-label="Search pages" placeholder="Search pages" autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />
            <kbd>{shortcut}</kbd>
          </form>
          <div className="dash-pages">
            {sections.map(([name, places]) => (
              <section key={name} aria-label={name}>
                <p>{name}</p>
                <ul>
                  {places.map(([path, title]) => {
                    const Icon = icons[path]
                    return (
                      <li key={path}>
                        <Link className={path === first ? 'tile first' : 'tile'} to={path} aria-current={path === pathname ? 'page' : undefined} onClick={() => setOpen(false)}>
                          <Icon aria-hidden="true" />{title}
                        </Link>
                      </li>
                    )
                  })}
                </ul>
              </section>
            ))}
            {showTheme && <button className="tile" onClick={changeTheme}>{dark ? <FiSun aria-hidden="true" /> : <FiMoon aria-hidden="true" />}{theme}</button>}
            {!sections.length && !showTheme && <p role="status">No page has this name.</p>}
          </div>
        </div>
      )}
    </div>
  )
}
