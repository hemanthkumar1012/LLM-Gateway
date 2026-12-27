import { useEffect, useRef, useState } from 'react'
import { FiMoon, FiSun } from 'react-icons/fi'
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from 'react-router'
import Account from './console/Account'
import Activity from './console/Activity'
import Alerts from './console/Alerts'
import AccountMenu from './components/AccountMenu'
import Dashboard from './components/Dashboard'
import Safe from './components/Safe'
import { icons } from './components/icons'
import Console from './console/Console'
import Design from './console/Design'
import Engineer from './console/Engineer'
import Join from './console/Join'
import Keys from './console/Keys'
import Mine from './console/Mine'
import Overview from './console/Overview'
import Playground from './console/Playground'
import Providers from './console/Providers'
import Reliability from './console/Reliability'
import Replays from './console/Replays'
import Requests from './console/Requests'
import RoutesPage from './console/Routes'
import Settings from './console/Settings'
import Team from './console/Team'
import { GatewayProvider } from './gateway'
import { Door, SessionProvider, useSession } from './session'
import Agent from './pages/Agent'
import Architecture from './pages/Architecture'
import Home from './pages/Home'
import Host from './pages/Host'
import HowItWorks, { repo } from './pages/HowItWorks'
import Live from './pages/Live'
import Monitor from './pages/Monitor'
import Privacy from './pages/Privacy'
import Results from './pages/Results'

const pages = [
  ['/', 'Home', Home],
  ['/architecture', 'Architecture', Architecture],
  ['/live', 'Live map', Live],
  ['/agent', 'Agent', Agent],
  ['/monitor', 'Monitoring', Monitor],
  ['/results', 'Results', Results],
  ['/how', 'How it works', HowItWorks],
  ['/privacy', 'Privacy', Privacy],
]

const Start = () => (useSession().workspace?.role === 'user' ? <Mine /> : <Overview />)

function useTheme() {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])
  const toggle = () => {
    const next = theme === 'dark' ? 'light' : 'dark'
    localStorage.setItem('theme', next)
    setTheme(next)
  }
  return [theme, toggle]
}

function Header() {
  const [theme, toggle] = useTheme()
  const { workspace, leave, hint } = useSession()
  const { pathname } = useLocation()
  const other = theme === 'dark' ? 'Light mode' : 'Dark mode'
  return (
    <header className={pathname.startsWith('/console') ? 'top at-console' : 'top'}>
      <Link className="name" to="/"><img src="/icon.svg" alt="" width="30" height="30" /> LLM Gateway</Link>
      <nav>
        {pages.slice(1, 6).map(([path, title]) => {
          const Icon = icons[path]
          return <NavLink key={path} to={path} end><Icon aria-hidden="true" />{title}</NavLink>
        })}
      </nav>
      <Link className="button primary" to="/console"><span>Open&nbsp;</span>console</Link>
      <Dashboard pages={pages} dark={theme === 'dark'} toggleTheme={toggle} />
      <button className="theme-switch" onClick={toggle} aria-label={other} title={other}><FiMoon className="moon" aria-hidden="true" /><FiSun className="sun" aria-hidden="true" /></button>
      {workspace?.email
        ? <AccountMenu />
        : hint && workspace === undefined
          ? <span className="my-account" aria-hidden="true"><span className="avatar empty" /></span>
          : <Link className="button theme" to="/" onClick={leave}>Sign in</Link>}
    </header>
  )
}

function PageTitle() {
  const { pathname, hash } = useLocation()
  const before = useRef('')
  useEffect(() => {
    const lists = ['/host', '/host/accounts'] // two views of one page, which stays where it is
    const stay = lists.includes(pathname) && lists.includes(before.current)
    before.current = pathname
    const place = hash && document.getElementById(hash.slice(1))
    if (place) place.scrollIntoView()
    else if (!stay) window.scrollTo(0, 0)
    const title = pathname.startsWith('/console') ? 'Console' : pathname.startsWith('/host') ? 'Host' : pages.find(([path]) => path === pathname)?.[1] ?? 'Page not found'
    document.title = pathname === '/' ? 'LLM Gateway by V. Hemanth Kumar' : `${title} | LLM Gateway by V. Hemanth Kumar`
  }, [pathname, hash])
  return null
}

// An error stays inside its page, and the next page starts fresh.
function PageSafe({ children }) {
  const { pathname } = useLocation()
  const page = pathname.startsWith('/host') ? 'host' : pathname.split('/').slice(0, 3).join('/')
  return <Safe key={page}>{children}</Safe>
}

export default function App() {
  return (
    <Safe>
    <BrowserRouter>
      <GatewayProvider>
        <SessionProvider>
        <PageTitle />
        <Header />
        <main>
          <PageSafe><Door><Routes>
            {pages.map(([path, , Page]) => <Route key={path} path={path} element={<Page />} />)}
            <Route path="/host" element={<Host />} />
            <Route path="/host/accounts" element={<Host page="accounts" />} />
            <Route path="/host/company/:id" element={<Host page="company" />} />
            <Route path="/host/:id" element={<Host page="account" />} />
            <Route path="/console/join" element={<Join />} />
            <Route path="/console" element={<Console />}>
              <Route index element={<Start />} />
              <Route path="mine" element={<Mine />} />
              <Route path="routes" element={<RoutesPage />} />
              <Route path="routes/:id" element={<RoutesPage />} />
              <Route path="providers" element={<Providers />} />
              <Route path="keys" element={<Keys />} />
              <Route path="playground" element={<Playground />} />
              <Route path="requests" element={<Requests />} />
              <Route path="engineer" element={<Engineer />} />
              <Route path="design" element={<Design />} />
              <Route path="reliability" element={<Reliability />} />
              <Route path="replays" element={<Replays />} />
              <Route path="replays/:id" element={<Replays />} />
              <Route path="alerts" element={<Alerts />} />
              <Route path="team" element={<Team />} />
              <Route path="activity" element={<Activity />} />
              <Route path="account" element={<Account />} />
              <Route path="settings" element={<Settings />} />
            </Route>
            <Route path="*" element={<div className="how"><section><h1>This page does not exist</h1><p><Link to="/">Go to the start page</Link></p></section></div>} />
          </Routes></Door></PageSafe>
        </main>
        <footer>
          <p>Built by <a href="https://hemanthkumar1012.github.io/Hemanth-kumar-portfolio/portfolio-v3.html">V. Hemanth Kumar</a>. <a href={repo}>Code on GitHub</a>. <Link to="/privacy">Privacy</Link></p>
          <p>Python, FastAPI, Redis, LangGraph, React, OpenTelemetry, Prometheus, Kubernetes and TLA+</p>
        </footer>
        </SessionProvider>
      </GatewayProvider>
    </BrowserRouter>
    </Safe>
  )
}
