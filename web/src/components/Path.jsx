import { describe, titleOf } from '../providers'

export default function Path({ stops }) {
  return stops.map(({ target, outcome }, i) => (
    <span key={i} className={outcome === 'ok' ? 'stop good' : 'stop'}>{titleOf(target)} {describe(outcome)} </span>
  ))
}

export const parsePath = (text) =>
  text.split(', ').filter(Boolean).map((part) => {
    const [target, outcome] = part.split('=')
    return { target, outcome }
  })
