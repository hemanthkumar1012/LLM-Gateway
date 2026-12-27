import { useEffect, useState } from 'react'
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from 'react-router'
import Account from './console/Account'
import Activity from './console/Activity'
import Alerts from './console/Alerts'
import Palette from './components/Palette'
import Console from './console/Console'
import Design from './console/Design'
import Engineer from './console/Engineer'
import Join from './console/Join'
import Keys from './console/Keys'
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
import Avatar from './console/Avatar'
import { Door, SessionProvider, useSession } from './session'
import Agent from './pages/Agent'
import Architecture from './pages/Architecture'
import Home from './pages/Home'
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
  const person = workspace?.email && (workspace.person.name || workspace.email)
  return (
    <header className="top">
      <Link className="name" to="/"><img src="/icon.svg" alt="" width="30" height="30" /> LLM Gateway</Link>
      <nav>
        {pages.slice(1, 6).map(([path, title]) => <NavLink key={path} to={path} end>{title}</NavLink>)}
      </nav>
      <Link className="button primary" to="/console"><span>Open </span>console</Link>
      <Palette pages={pages} actions={[[theme === 'dark' ? 'Light mode' : 'Dark mode', toggle]]} />
      <button className="theme" onClick={toggle}>{theme === 'dark' ? 'Light' : 'Dark'}<span> mode</span></button>
      {person
        ? <Link className="my-account" to="/console/account" title={`Account of ${person}`} aria-label="Account"><Avatar src={workspace.person.photo && `/api/account/photo?${workspace.person.photo}`} name={person} /></Link>
        : hint && workspace === undefined
          ? <span className="my-account" aria-hidden="true"><span className="avatar empty" /></span>
          : <button className="theme" onClick={leave}>Sign in</button>}
    </header>
  )
}

function PageTitle() {
  const { pathname, hash } = useLocation()
  useEffect(() => {
    const place = hash && document.getElementById(hash.slice(1))
    if (place) place.scrollIntoView()
    else window.scrollTo(0, 0)
    const title = pathname.startsWith('/console') ? 'Console' : pages.find(([path]) => path === pathname)?.[1] ?? 'Page not found'
    document.title = pathname === '/' ? 'LLM Gateway by V. Hemanth Kumar' : `${title} | LLM Gateway by V. Hemanth Kumar`
  }, [pathname, hash])
  return null
}

export default function App() {
  return (
    <BrowserRouter>
      <GatewayProvider>
        <SessionProvider>
        <PageTitle />
        <Header />
        <main>
          <Door><Routes>
            {pages.map(([path, , Page]) => <Route key={path} path={path} element={<Page />} />)}
            <Route path="/console/join" element={<Join />} />
            <Route path="/console" element={<Console />}>
              <Route index element={<Overview />} />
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
            <Route path="*" element={<section className="how"><h1>This page does not exist</h1><p><Link to="/">Go to the start page</Link></p></section>} />
          </Routes></Door>
        </main>
        <footer>
          <p>Built by <a href="https://hemanthkumar1012.github.io/Hemanth-kumar-portfolio/portfolio-v3.html">V. Hemanth Kumar</a>. <a href={repo}>Code on GitHub</a>. <Link to="/privacy">Privacy</Link></p>
          <p>Python, FastAPI, Redis, LangGraph, React, OpenTelemetry, Prometheus, Kubernetes and TLA+</p>
        </footer>
        </SessionProvider>
      </GatewayProvider>
    </BrowserRouter>
  )
}
