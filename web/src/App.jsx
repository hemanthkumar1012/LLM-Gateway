import { useEffect } from 'react'
import Agent from './components/Agent'
import HowItWorks, { repo } from './components/HowItWorks'
import Live from './components/Live'
import Results from './components/Results'

export default function App() {
  // The browser looks for #agent before React has drawn it.
  useEffect(() => {
    if (window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView()
  }, [])

  return (
    <>
      <header className="top">
        <a className="name" href="#live"><img src="/icon.svg" alt="" width="30" height="30" /> LLM Gateway</a>
        <nav>
          <a href="#live">Live</a>
          <a href="#agent">Agent</a>
          <a href="#results">Results</a>
          <a href="#how">How it works</a>
          <a href={repo}>GitHub</a>
        </nav>
      </header>
      <main>
        <Live />
        <Agent />
        <Results />
        <HowItWorks />
      </main>
      <footer>
        <p>Built by <a href="https://hemanthkumar1012.github.io/Hemanth-kumar-portfolio/portfolio-v3.html">V. Hemanth Kumar</a></p>
        <p>Python, FastAPI, Redis, LangGraph, React, OpenTelemetry, Prometheus, Grafana and Docker</p>
      </footer>
    </>
  )
}
