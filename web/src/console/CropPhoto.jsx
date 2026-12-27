import { useEffect, useRef, useState } from 'react'
import { FiMinus, FiPlus, FiRotateCw } from 'react-icons/fi'
import { drawPhoto, fit, packPhoto } from './photo'

const MOST = 4
const start = { x: 0, y: 0, zoom: 1, turns: 0 }

// Move the photo with a finger, the mouse or the arrow keys, and zoom with two fingers, the wheel or the slider.
export default function CropPhoto({ picture, busy, error, onSave, onCancel }) {
  const dialog = useRef(null)
  const canvas = useRef(null)
  const fingers = useRef(new Map())
  const [view, setView] = useState(start)

  const change = (next) => setView((now) => fit(picture, { ...now, ...next(now) }))
  const zoomTo = (zoom) => change((v) => {
    const to = Math.min(MOST, Math.max(1, zoom))
    return { zoom: to, x: (v.x * to) / v.zoom, y: (v.y * to) / v.zoom }
  })

  useEffect(() => { dialog.current.showModal() }, [])
  useEffect(() => { drawPhoto(canvas.current, picture, view) }, [picture, view])
  useEffect(() => {
    const box = canvas.current
    const wheel = (e) => { e.preventDefault(); change((v) => { const zoom = Math.min(MOST, Math.max(1, v.zoom * Math.exp(-e.deltaY / 500))); return { zoom, x: (v.x * zoom) / v.zoom, y: (v.y * zoom) / v.zoom } }) }
    box.addEventListener('wheel', wheel, { passive: false })
    return () => box.removeEventListener('wheel', wheel)
  }, [picture])

  const spread = () => { const [a, b] = [...fingers.current.values()]; return Math.hypot(a.x - b.x, a.y - b.y) }
  function down(e) {
    e.currentTarget.setPointerCapture(e.pointerId)
    fingers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
  }
  function move(e) {
    const before = fingers.current.get(e.pointerId)
    if (!before) return
    const two = fingers.current.size === 2
    const wide = two && spread()
    fingers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const by = two ? spread() / wide : 1
    const side = e.currentTarget.clientWidth * (two ? 2 : 1) // with two fingers each one moves half
    const [dx, dy] = [(e.clientX - before.x) / side, (e.clientY - before.y) / side]
    change((v) => {
      const zoom = Math.min(MOST, Math.max(1, v.zoom * by))
      return { zoom, x: (v.x * zoom) / v.zoom + dx, y: (v.y * zoom) / v.zoom + dy }
    })
  }
  const up = (e) => fingers.current.delete(e.pointerId)

  function press(e) {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]
    if (!step) return
    e.preventDefault()
    change((v) => ({ x: v.x + step[0] * 0.02, y: v.y + step[1] * 0.02 }))
  }

  return (
    <dialog ref={dialog} className="crop" aria-labelledby="crop-title" onCancel={(e) => { e.preventDefault(); if (!busy) onCancel() }}>
      <h2 id="crop-title">Adjust your photo</h2>
      <p className="quiet small">Drag to move it. Zoom until your face fits the circle.</p>
      <div className="crop-frame">
        <canvas ref={canvas} width="640" height="640" tabIndex="0" role="img" aria-label="Your photo. Move it with the arrow keys."
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onKeyDown={press} />
        <i aria-hidden="true" />
      </div>
      <div className="crop-tools">
        <button type="button" aria-label="Zoom out" onClick={() => zoomTo(view.zoom - 0.2)}><FiMinus /></button>
        <input type="range" aria-label="Zoom" min="1" max={MOST} step="0.01" value={view.zoom} onChange={(e) => zoomTo(Number(e.target.value))} />
        <button type="button" aria-label="Zoom in" onClick={() => zoomTo(view.zoom + 0.2)}><FiPlus /></button>
        <button type="button" aria-label="Turn right" onClick={() => change((v) => ({ turns: (v.turns + 1) % 4, x: -v.y, y: v.x }))}><FiRotateCw /></button>
      </div>
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="crop-end">
        <button type="button" disabled={busy} onClick={onCancel}>Cancel</button>
        <button type="button" className="primary" disabled={busy} onClick={() => onSave(packPhoto(picture, view))}>{busy ? 'Saving' : 'Save photo'}</button>
      </div>
    </dialog>
  )
}
