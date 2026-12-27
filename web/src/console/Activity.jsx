import { useState } from 'react'
import { get } from './api'
import useData from './useData'
import Loading from '../components/Loading'

const PAGE = 50
const when = (s) => new Date(s * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export default function Activity() {
  const { data: first } = useData(`/events?limit=${PAGE}`)
  const [older, setOlder] = useState([])
  const [atEnd, setAtEnd] = useState(false)
  if (!first) return <Loading>Loading the activity log</Loading>
  const rows = [...first, ...older]

  async function more() {
    const next = await get(`/events?limit=${PAGE}&before=${rows.at(-1).created_at}`)
    setOlder([...older, ...next])
    setAtEnd(next.length < PAGE)
  }

  return (
    <>
      <h1>Activity</h1>
      <p className="lead">Every change in this workspace, and who made it.</p>
      <div className="scroll">
        <table>
          <thead><tr><th>Time</th><th>What</th><th>Who</th></tr></thead>
          <tbody>{rows.map((e) => <tr key={e.id}><td className="nowrap">{when(e.created_at)}</td><td>{e.text}</td><td>{e.who ?? 'Gateway'}</td></tr>)}</tbody>
        </table>
      </div>
      {first.length === PAGE && !atEnd && <button onClick={more}>Show older</button>}
    </>
  )
}
