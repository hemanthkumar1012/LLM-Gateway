import { useGateway } from '../gateway'
import { modes } from '../providers'

export default function ConditionSelect({ provider }) {
  const { status, modes: current, changeMode } = useGateway()
  return (
    <select
      aria-label={`Condition of ${provider.title}`}
      value={current[provider.name] ?? 'ok'}
      disabled={!status}
      onChange={(e) => changeMode(provider.name, e.target.value)}
    >
      {modes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select>
  )
}
