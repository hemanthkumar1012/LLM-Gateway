import { useEffect, useRef } from 'react'

const BEND = 46 // how far the edge moves the picture behind it
const EDGE = 22 // how wide the bent edge is

// The rim of a thick piece of glass bends what lies behind it. This paints a map for the browser: red says how far
// to look to the side, green how far up or down, and grey means straight through.
function paintMap(w, h, radius) {
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const c = canvas.getContext('2d')
  const picture = c.createImageData(w, h)
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const [px, py] = [x + 0.5 - w / 2, y + 0.5 - h / 2]
      const [qx, qy] = [Math.abs(px) - w / 2 + radius, Math.abs(py) - h / 2 + radius]
      const [ox, oy] = [Math.max(qx, 0), Math.max(qy, 0)]
      const corner = Math.hypot(ox, oy)
      const inside = radius - corner - Math.min(Math.max(qx, qy), 0) // distance to the edge
      const depth = Math.max(0, 1 - inside / EDGE)
      const force = 1 - Math.sqrt(1 - Math.min(1, depth) ** 2)
      const [nx, ny] = corner ? [(ox / corner) * Math.sign(px), (oy / corner) * Math.sign(py)] : qy > qx ? [0, Math.sign(py)] : [Math.sign(px), 0]
      const i = (y * w + x) * 4
      picture.data.set([128 - nx * force * 127, 128 - ny * force * 127, 128, 255], i)
    }
  }
  c.putImageData(picture, 0, 0)
  return canvas.toDataURL()
}

// Only Chrome, Edge and their relatives can bend a backdrop. Everywhere else the glass is frosted.
const canBend = () => Boolean(navigator.userAgentData?.brands?.some(({ brand }) => brand === 'Chromium'))

export default function useLens() {
  const bar = useRef(null)
  useEffect(() => {
    if (!canBend()) return
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
    svg.setAttribute('aria-hidden', 'true')
    svg.style.cssText = 'position: absolute; width: 0; height: 0'
    document.body.append(svg)
    const fit = () => {
      const [w, h] = [bar.current.offsetWidth, bar.current.offsetHeight]
      if (!w || !h) return
      const area = `x="0" y="0" width="${w}" height="${h}"`
      svg.innerHTML = `<filter id="lens" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB" ${area}>
        <feImage href="${paintMap(w, h, Math.min(32, h / 2))}" ${area} result="map" />
        <feDisplacementMap in="SourceGraphic" in2="map" scale="${BEND * 2}" xChannelSelector="R" yChannelSelector="G" />
      </filter>`
      bar.current.dataset.lens = ''
    }
    const sizes = new ResizeObserver(fit)
    sizes.observe(bar.current)
    return () => {
      sizes.disconnect()
      svg.remove()
    }
  }, [])
  return bar
}
