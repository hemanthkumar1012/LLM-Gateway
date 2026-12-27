import { Component } from 'react'

const KEY = 'reloaded-at'
const AGAIN_MS = 60000

// Without this, one error anywhere would leave an empty page. The usual reason is a tab that was open during an
// update of the site, and then a reload helps. It happens once by itself; after that the visitor decides.
export default class Safe extends Component {
  state = { broken: false, reloading: false }

  static getDerivedStateFromError() {
    return { broken: true }
  }

  componentDidCatch(error) {
    console.error(error)
    if (this.props.quiet) return
    try {
      if (Date.now() - Number(sessionStorage.getItem(KEY)) < AGAIN_MS) return
      sessionStorage.setItem(KEY, Date.now())
    } catch {
      return // no storage, so nothing would stop it from reloading for ever
    }
    this.setState({ reloading: true })
    location.reload()
  }

  render() {
    if (!this.state.broken) return this.props.children
    if (this.props.quiet) return null // only a decoration
    if (this.state.reloading) return <div className="loading" role="status"><i aria-hidden="true" /><p>Loading the newest version</p></div>
    return (
      <section className="page" role="alert">
        <h1>This page stopped working</h1>
        <p className="lead">Your work on the server is safe. Reload the page, and if it happens again, open another one.</p>
        <p className="actions"><button className="primary" onClick={() => location.reload()}>Reload</button><a className="button" href="/">Start page</a></p>
      </section>
    )
  }
}
