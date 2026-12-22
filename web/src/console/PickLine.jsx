import { useState } from 'react'
import { Link } from 'react-router'
import useData from './useData'

export default function PickLine({ providers, taken, takenText, action, onPick, children }) {
  const [providerId, setProviderId] = useState('')
  const [model, setModel] = useState('')
  const { data: models, error } = useData(providerId ? `/providers/${providerId}/models` : '/me')
  const list = Array.isArray(models) ? models : []
  const repeated = taken.some((t) => t.provider_id === providerId && t.model === model)

  function pick() {
    const prices = list.find((m) => m.id === model)?.prices ?? [0, 0]
    onPick({ provider_id: providerId, model, input_per_m: prices[0], output_per_m: prices[1] })
    setModel('')
    setProviderId('')
  }

  return (
    <div className="add-line">
      <label>Provider
        <select value={providerId} onChange={(e) => { setProviderId(e.target.value); setModel('') }}>
          <option value="">Choose a provider</option>
          {providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </label>
      <label>Model
        <input type="text" list={`models-${action}`} value={model} disabled={!providerId} placeholder={providerId && !list.length && !error ? 'Loading models' : 'Type to search'} onChange={(e) => setModel(e.target.value)} />
        <datalist id={`models-${action}`}>{list.map((m) => <option key={m.id} value={m.id} />)}</datalist>
      </label>
      <button type="button" disabled={!providerId || !model || repeated} onClick={pick}>{action}</button>
      <p className="quiet small">
        {error && providerId ? error : repeated ? takenText : children ?? <>Missing a provider? <Link to="/console/providers">Connect one</Link>. If a price stays at 0, type it in, or costs will be too low.</>}
      </p>
    </div>
  )
}
