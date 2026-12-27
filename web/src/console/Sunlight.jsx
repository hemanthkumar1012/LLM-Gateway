import { useEffect, useRef } from 'react'

// Afternoon sun on a plain wall: the light of a window, and the shadow of a plant that moves in the wind.
// It is drawn on a very small canvas and made large and soft with CSS, so it costs little on a phone.
const WIDTH = 320
const FRAME_MS = 33

// Wind comes in slow gusts. Waves whose lengths do not fit together never repeat visibly.
const wind = (t) => 0.55 * Math.sin(t * 0.31) + 0.3 * Math.sin(t * 0.73 + 1.7) + 0.15 * Math.sin(t * 1.61 + 0.4)
const gust = (t) => 0.55 + 0.45 * Math.sin(t * 0.17 + 0.6) * Math.sin(t * 0.071 + 2)

// x, y: where the branch starts, in parts of the picture. depth: how far from the wall; far ones are softer and move more.
const branches = [
  { x: 1.06, y: 0.3, angle: 3.5, length: 0.62, bend: 0.55, leaves: 15, size: 0.115, depth: 1, phase: 0 },
  { x: 1.05, y: 0.62, angle: 3.75, length: 0.66, bend: 0.4, leaves: 16, size: 0.12, depth: 0.7, phase: 1.3 },
  { x: 1.02, y: 1.05, angle: 4.15, length: 0.7, bend: 0.35, leaves: 17, size: 0.12, depth: 0.4, phase: 2.9 },
  { x: -0.05, y: 1.02, angle: 5.3, length: 0.6, bend: -0.5, leaves: 14, size: 0.115, depth: 0.55, phase: 4.1 },
  { x: -0.06, y: 0.72, angle: 5.75, length: 0.5, bend: -0.5, leaves: 13, size: 0.1, depth: 0.9, phase: 5.2 },
]

function leaf(pen, x, y, angle, length) {
  const [dx, dy] = [Math.cos(angle) * length, Math.sin(angle) * length]
  const [nx, ny] = [-dy * 0.13, dx * 0.13]
  pen.beginPath()
  pen.moveTo(x, y)
  pen.quadraticCurveTo(x + dx * 0.4 + nx, y + dy * 0.4 + ny, x + dx, y + dy)
  pen.quadraticCurveTo(x + dx * 0.4 - nx, y + dy * 0.4 - ny, x, y)
  pen.fill()
}

function branch(pen, b, w, h, t) {
  const unit = Math.max(w * 0.75, h * 0.8)
  const push = wind(t + b.phase * 0.6) * gust(t) * (0.05 + 0.05 * b.depth)
  let [x, y, angle] = [b.x * w, b.y * h, b.angle + push * 0.5]
  const step = (b.length * unit) / b.leaves
  for (let i = 0; i < b.leaves; i++) {
    const part = i / b.leaves
    angle += (b.bend + push * 2.2 * part) / b.leaves
    const [nx, ny] = [x + Math.cos(angle) * step, y + Math.sin(angle) * step]
    pen.lineWidth = 1.6 * (1 - part) + 0.5
    pen.beginPath()
    pen.moveTo(x, y)
    pen.lineTo(nx, ny)
    pen.stroke()
    x = nx
    y = ny
    const size = b.size * unit * Math.sin(Math.PI * (0.18 + 0.74 * part)) * 1.15
    const flutter = 0.09 * gust(t) * Math.sin(t * (1.9 + (i % 5) * 0.23) + i * 1.7 + b.phase)
    leaf(pen, x, y, angle + 0.85 - part * 0.35 + flutter + push, size)
    leaf(pen, x, y, angle - 0.85 + part * 0.35 + flutter * 0.8 + push, size)
  }
}

export function paint(pen, w, h, t) {
  // black is shadow, white is sun
  pen.fillStyle = '#000'
  pen.fillRect(0, 0, w, h)
  const sun = 0.9 + 0.1 * Math.sin(t * 0.11) // thin clouds
  pen.save()
  pen.transform(1, 0.16, -0.34, 1, h * 0.2, -w * 0.05)
  pen.fillStyle = `rgb(255 255 255 / ${sun})`
  const [columns, rows, gap] = [w > h ? 4 : 2, w > h ? 2 : 3, 7]
  const [pw, ph] = [(w * 1.04) / columns, (h * 1.12) / rows]
  for (let c = 0; c < columns; c++) for (let r = 0; r < rows; r++) pen.fillRect(c * pw + gap / 2, r * ph - h * 0.03 + gap / 2, pw - gap, ph - gap)
  pen.restore()
  for (const b of branches) {
    pen.fillStyle = pen.strokeStyle = `rgb(0 0 0 / ${0.86 - b.depth * 0.42})`
    branch(pen, b, w, h, t)
  }
}

export default function Sunlight() {
  const ref = useRef(null)
  useEffect(() => {
    const canvas = ref.current // React empties the ref before the last frame is cancelled
    const pen = canvas.getContext('2d')
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches
    let frame
    let last = 0
    const size = () => {
      const { clientWidth, clientHeight } = canvas
      canvas.width = clientWidth > clientHeight ? WIDTH : Math.round((WIDTH * clientWidth) / clientHeight)
      canvas.height = Math.round((canvas.width * clientHeight) / clientWidth)
      paint(pen, canvas.width, canvas.height, last / 1000)
    }
    const draw = (now) => {
      frame = requestAnimationFrame(draw)
      if (now - last < FRAME_MS) return
      last = now
      paint(pen, canvas.width, canvas.height, now / 1000)
    }
    const watch = new ResizeObserver(size)
    watch.observe(canvas)
    if (!still) frame = requestAnimationFrame(draw)
    return () => { cancelAnimationFrame(frame); watch.disconnect() }
  }, [])
  return <div className="sunlight" aria-hidden="true"><canvas ref={ref} /></div>
}
