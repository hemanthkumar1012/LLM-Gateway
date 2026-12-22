import { useEffect, useState } from 'react'
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from 'react-router'
import { GatewayProvider } from './gateway'
import Agent from './pages/Agent'
import Home from './pages/Home'
import HowItWorks, { repo } from './pages/HowItWorks'
import Monitor from './pages/Monitor'
import Results from './pages/Results'

const pages = [
  ['/', 'Live map', Home],
  ['/agent', 'Agent', Agent],
  ['/monitor', 'Monitoring', Monitor],
  ['/results', 'Results', Results],
  ['/how', 'How it works', HowItWorks],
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
  return (
    <header className="top">
      <Link className="name" to="/"><img src="/icon.svg" alt="" width="30" height="30" /> LLM Gateway</Link>
      <nav>
        {pages.map(([path, title]) => <NavLink key={path} to={path} end>{title}</NavLink>)}
        <a href={repo}>GitHub</a>
      </nav>
      <button className="theme" onClick={toggle}>{theme === 'dark' ? 'Light mode' : 'Dark mode'}</button>
    </header>
  )
}

function PageTitle() {
  const { pathname } = useLocation()
  useEffect(() => {
    window.scrollTo(0, 0)
    const title = pages.find(([path]) => path === pathname)?.[1] ?? 'Page not found'
    document.title = `${title} | LLM Gateway by V. Hemanth Kumar`
  }, [pathname])
  return null
}

export default function App() {
  return (
    <BrowserRouter>
      <GatewayProvider>
        <PageTitle />
        <Header />
        <main>
          <Routes>
            {pages.map(([path, , Page]) => <Route key={path} path={path} element={<Page />} />)}
            <Route path="*" element={<section className="how"><h1>This page does not exist</h1><p><Link to="/">Go to the live map</Link></p></section>} />
          </Routes>
        </main>
        <footer>
          <p>Built by <a href="https://hemanthkumar1012.github.io/Hemanth-kumar-portfolio/portfolio-v3.html">V. Hemanth Kumar</a></p>
          <p>Python, FastAPI, Redis, LangGraph, React, OpenTelemetry, Prometheus, Grafana and Docker</p>
        </footer>
      </GatewayProvider>
    </BrowserRouter>
  )
}
