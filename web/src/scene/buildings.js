// The signal box, the station halls, the signals, and the line of poles.
import {
  BufferGeometry, CanvasTexture, CylinderGeometry, DoubleSide, Float32BufferAttribute, Group, Line, LineBasicMaterial, Mesh, MeshStandardMaterial,
  PlaneGeometry, Shape, ShapeGeometry, SRGBColorSpace, TorusGeometry, Vector3,
} from 'three'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import { box, pipe } from './shapes'

const put = (geometry, x, y, z) => geometry.translate(x, y, z)
export function add(parent, parts, look, shadow = true) {
  const list = [parts].flat().map((g) => (g.index ? g.toNonIndexed() : g))
  const mesh = new Mesh(list.length > 1 ? mergeGeometries(list) : list[0], look)
  mesh.castShadow = shadow
  mesh.receiveShadow = true
  parent.add(mesh)
  return mesh
}

function shade(parent, m, w, d, y = 0.02) {
  const patch = new Mesh(new PlaneGeometry(w * 1.6, d * 1.6).rotateX(-Math.PI / 2), m.shade)
  patch.position.y = y
  parent.add(patch)
}

function sign(text, wide, high) {
  const canvas = document.createElement('canvas')
  canvas.height = 128
  canvas.width = Math.round((128 * wide) / high)
  const c = canvas.getContext('2d')
  c.fillStyle = '#15171a'
  c.fillRect(0, 0, canvas.width, 128)
  c.strokeStyle = '#e8e6df'
  c.lineWidth = 5
  c.strokeRect(9, 9, canvas.width - 18, 110)
  c.fillStyle = '#f4f2ec'
  let size = 74
  do c.font = `800 ${size}px 'Overpass Variable', sans-serif`
  while (c.measureText(text).width > canvas.width - 50 && (size -= 3) > 30)
  c.textAlign = 'center'
  c.textBaseline = 'middle'
  c.fillText(text, canvas.width / 2, 71)
  const map = new CanvasTexture(canvas)
  map.colorSpace = SRGBColorSpace
  map.anisotropy = 8
  return new MeshStandardMaterial({ map, roughness: 0.5, emissive: '#ffffff', emissiveMap: map, emissiveIntensity: 0.12 })
}

// A roof with four slopes.
function hipRoof(w, d, high, ridge) {
  const [x, z, r] = [w / 2, d / 2, ridge / 2]
  const slope = Math.hypot(z, high)
  const end = Math.hypot(x - r, high)
  const faces = [
    [[-x, 0, z, 0, 0], [x, 0, z, w, 0], [r, high, 0, x + r, slope], [-r, high, 0, x - r, slope]],
    [[x, 0, -z, 0, 0], [-x, 0, -z, w, 0], [-r, high, 0, x + r, slope], [r, high, 0, x - r, slope]],
    [[x, 0, z, 0, 0], [x, 0, -z, d, 0], [r, high, 0, z, end]],
    [[-x, 0, -z, 0, 0], [-x, 0, z, d, 0], [-r, high, 0, z, end]],
  ]
  const [positions, uvs] = [[], []]
  for (const face of faces) {
    for (let i = 2; i < face.length; i++) for (const [px, py, pz, u, v] of [face[0], face[i - 1], face[i]]) { positions.push(px, py, pz); uvs.push(u, v) }
  }
  const geometry = new BufferGeometry()
  geometry.setAttribute('position', new Float32BufferAttribute(positions, 3))
  geometry.setAttribute('uv', new Float32BufferAttribute(uvs, 2))
  geometry.computeVertexNormals()
  return geometry
}

// ---- the signal box is the gateway
export function makeSignalBox(scene, m) {
  const group = new Group()
  scene.add(group)
  const [w, d] = [9, 5.4]
  shade(group, m, w + 1.6, d + 1.6)
  add(group, put(box(w + 0.3, 0.5, d + 0.3), 0, 0.2, 0), m.concrete)
  add(group, put(box(w, 4.2, d), 0, 2.5, 0), m.brick)
  add(group, [put(box(w + 0.14, 0.16, d + 0.14), 0, 4.55, 0), put(box(w + 0.3, 0.14, d + 0.3), 0, 4.7, 0)], m.concrete)
  const room = new MeshStandardMaterial({ color: '#6b5a48', roughness: 1, emissive: '#ffb765' })
  add(group, [put(box(w - 0.5, 0.1, d - 0.5), 0, 4.8, 0), put(box(w - 0.6, 2.5, 0.1), 0, 6, -d / 2 + 0.6), put(box(5.4, 1.1, 0.7), 0, 5.35, -1.2), put(box(1, 0.9, 1), 2.6, 5.2, 0.6)], room)
  const pane = m.glass.clone()
  Object.assign(pane, { transparent: true, opacity: 0.55 })
  add(group, put(box(w - 0.1, 2.3, d - 0.1), 0, 6.05, 0), pane, false)
  const frames = [put(box(w + 0.06, 0.24, d + 0.06), 0, 4.88, 0), put(box(w + 0.06, 0.26, d + 0.06), 0, 7.12, 0)]
  for (let i = 0; i <= 8; i++) {
    const thick = i % 2 ? 0.07 : 0.17
    for (const s of [-1, 1]) frames.push(put(box(thick, 2.2, 0.12), -w / 2 + (i * w) / 8, 6, (s * d) / 2))
  }
  for (let i = 0; i <= 4; i++) for (const s of [-1, 1]) frames.push(put(box(0.12, 2.2, i % 2 ? 0.07 : 0.17), (s * w) / 2, 6, -d / 2 + (i * d) / 4))
  for (const s of [-1, 1]) frames.push(put(box(w, 0.06, 0.1), 0, 6.3, (s * d) / 2), put(box(0.1, 0.06, d), (s * w) / 2, 6.3, 0))
  add(group, frames, m.frame)
  add(group, put(box(w + 1.5, 0.2, d + 1.5), 0, 7.3, 0), m.frame)
  add(group, put(hipRoof(w + 1.6, d + 1.6, 2.1, 4.2), 0, 7.4, 0), m.slate)
  add(group, put(box(0.75, 2.2, 0.75), 2.6, 9.3, -0.7), m.brick)
  add(group, [put(box(0.95, 0.16, 0.95), 2.6, 10.45, -0.7), put(pipe(0.16, 0.2, 0.6), 2.6, 10.8, -0.7)], m.concrete)
  // Gutter, pipe, and a stair with a landing.
  add(group, [put(pipe(0.07, 0.07, w + 1.7).rotateZ(Math.PI / 2), 0, 7.36, d / 2 + 0.82), put(pipe(0.06, 0.06, 6.8), w / 2 + 0.1, 3.8, d / 2 + 0.12)], m.steel)
  const steps = []
  const rails = []
  for (let i = 0; i < 14; i++) steps.push(put(box(0.34, 0.06, 1.1), -w / 2 - 1.5 - (13 - i) * 0.33, 0.4 + i * 0.32, d / 2 - 0.7))
  steps.push(put(box(1.5, 0.08, 1.5), -w / 2 - 0.75, 4.78, d / 2 - 0.8))
  for (const z of [d / 2 - 1.3, d / 2 - 0.1]) {
    rails.push(put(pipe(0.03, 0.03, 6.1, 6).rotateZ(-0.822), -w / 2 - 3.65, 3.55, z), put(pipe(0.04, 0.04, 6.1, 6).rotateZ(-0.822), -w / 2 - 3.65, 2.5, z), put(pipe(0.03, 0.03, 1.5, 6).rotateZ(Math.PI / 2), -w / 2 - 0.75, 5.75, z))
    for (let i = 0; i < 5; i++) rails.push(put(pipe(0.025, 0.025, 1, 6), -w / 2 - 1.5 - i * 1.05, 5.25 - i * 1.02, z))
  }
  for (const [x, z] of [[-1.4, -0.1], [-1.4, -1.4]]) rails.push(put(pipe(0.06, 0.06, 4.7, 6), -w / 2 + x, 2.4, d / 2 + z))
  add(group, [...steps, ...rails], m.steel)
  add(group, put(box(0.95, 2.1, 0.1), -3.1, 1.5, d / 2 + 0.02), m.steel)
  add(group, [put(box(1.15, 0.12, 0.2), -3.1, 2.62, d / 2 + 0.05), put(box(1.3, 0.18, 0.4), -3.1, 0.42, d / 2 + 0.2)], m.concrete)
  add(group, put(new PlaneGeometry(6.6, 1.2), 0.6, 3.6, d / 2 + 0.09), sign('LLM Gateway', 6.6, 1.2), false)
  add(group, put(box(6.75, 1.35, 0.08), 0.6, 3.6, d / 2 + 0.03), m.steel)
  return { group, room }
}

// ---- a station: an arched hall over the track, brick at the foot, glass in the gable
const R = 6
const FOOT = 1.7
export function makeStation(scene, m, { x, z, length, name, tint }) {
  const group = new Group()
  group.position.set(x, 0, z)
  scene.add(group)
  const arch = (radius, high, open) => {
    const g = new CylinderGeometry(radius, radius, high, 40, 1, open, 0, Math.PI)
    const uv = g.attributes.uv
    for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getY(i) * high, uv.getX(i) * radius * Math.PI)
    return g.rotateX(-Math.PI / 2).rotateY(Math.PI / 2).rotateX(Math.PI / 2).rotateX(Math.PI / 2)
  }
  shade(group, m, length + 2.4, R * 2 + 2.2)
  const roof = m.roofSteel(tint)
  roof.side = DoubleSide
  add(group, put(arch(R, length, true), 0, FOOT, 0), roof)
  const bands = []
  for (let i = 0; i <= 6; i++) bands.push(put(arch(R + 0.07, 0.16, true), -length / 2 + (i * length) / 6, FOOT, 0))
  const steel = m.steel.clone()
  steel.side = DoubleSide
  add(group, bands, steel)
  const ring = (radius, thick, at) => put(new TorusGeometry(radius, thick, 8, 48, Math.PI).rotateY(Math.PI / 2), at, FOOT, 0)
  add(group, [ring(R, 0.17, -length / 2), ring(R, 0.17, length / 2), ring(R - 0.5, 0.07, -length / 2 + 0.1)], m.steel)
  // The gable: glass above the trains, held by steel bars.
  const low = 3.7
  const half = Math.sqrt(R * R - low * low)
  const gable = new Shape()
  gable.moveTo(half, low)
  gable.absarc(0, 0, R, Math.asin(low / R), Math.PI - Math.asin(low / R), false)
  gable.closePath()
  const pane = m.glass.clone()
  Object.assign(pane, { transparent: true, opacity: 0.5, side: DoubleSide })
  add(group, put(new ShapeGeometry(gable, 24).rotateY(-Math.PI / 2), -length / 2 + 0.05, FOOT, 0), pane, false)
  const bars = [put(box(0.16, 0.2, half * 2), -length / 2, FOOT + low, 0)]
  for (let i = -3; i <= 3; i++) {
    const top = Math.sqrt(R * R - (i * 1.25) ** 2)
    bars.push(put(box(0.09, top - low, 0.07), -length / 2, FOOT + (top + low) / 2, i * 1.25))
  }
  add(group, bars, m.steel)
  const lamps = new MeshStandardMaterial({ color: '#ffffff', emissive: '#ffe2b0' })
  const inside = new MeshStandardMaterial({ color: '#8b8378', roughness: 1, emissive: '#ffcf94' })
  for (const s of [-1, 1]) {
    add(group, put(box(length, FOOT + 0.1, 0.45), 0, FOOT / 2, s * R), m.brick)
    add(group, put(box(length + 0.2, 0.14, 0.62), 0, FOOT + 0.06, s * R), m.concrete)
    add(group, put(box(length + 3, 1.15, 3.1), -1.5, 0.5, s * 3.95), m.concrete)
    add(group, put(box(length + 3, 0.03, 0.16), -1.5, 1.09, s * 2.62), m.yellow, false)
    add(group, put(box(length - 2, 0.07, 0.22), 0, 6.1, s * 2.4), lamps, false)
  }
  const back = add(group, put(new ShapeGeometry(new Shape().absarc(0, 0, R - 0.05, 0, Math.PI, false), 32).rotateY(-Math.PI / 2), length / 2 - 0.2, FOOT, 0), inside, false)
  back.material.side = DoubleSide
  add(group, put(box(0.2, FOOT, R * 2), length / 2 - 0.2, FOOT / 2, 0), inside, false)
  if (name) {
    add(group, put(new PlaneGeometry(6, 0.95).rotateY(-Math.PI / 2), -length / 2 - 0.16, FOOT + low + 0.62, 0), sign(name, 6, 0.95), false)
    add(group, put(box(0.1, 1.05, 6.1), -length / 2 - 0.09, FOOT + low + 0.62, 0), m.steel)
  }
  return { roof, lamps, inside }
}

// ---- signals
export function makeSignal(scene, m, x, z) {
  add(scene, put(box(0.8, 0.5, 0.8), x, 0.15, z), m.concrete)
  const parts = [put(pipe(0.09, 0.12, 6), x, 3.2, z), put(box(0.5, 0.06, 1), x + 0.1, 5.2, z)]
  for (const s of [-0.17, 0.17]) parts.push(put(pipe(0.02, 0.02, 5, 5), x + 0.36, 2.8, z + s))
  for (let i = 0; i < 14; i++) parts.push(put(box(0.03, 0.03, 0.36), x + 0.36, 0.6 + i * 0.34, z))
  add(scene, parts, m.steel)
  const hood = (y) => {
    const g = new CylinderGeometry(0.3, 0.3, 0.55, 20, 1, true, 0, Math.PI * 1.15)
    return put(g.rotateY(-0.12 - Math.PI / 2 - Math.PI * 0.075 + Math.PI / 2).rotateZ(Math.PI / 2), x - 0.4, y, z)
  }
  const black = m.rubber.clone()
  black.side = DoubleSide
  add(scene, [put(box(0.3, 2.6, 0.9), x, 7, z), put(box(0.05, 3, 1.3), x + 0.12, 7, z), ...[0, 1, 2].map((i) => hood(7.8 - i * 0.8))], black)
  return ['#ff2a1c', '#ffab1a', '#1fe08c'].map((color, i) => {
    const bulb = add(scene, put(new CylinderGeometry(0.24, 0.24, 0.06, 24).rotateZ(Math.PI / 2), x - 0.17, 7.8 - i * 0.8, z), new MeshStandardMaterial({ color: '#0c0c0c', emissive: color, roughness: 0.2 }), false)
    return { bulb, color, x: x - 0.6, y: 7.8 - i * 0.8, z }
  })
}

// ---- poles and wires
export function makePoles(scene, m, z) {
  const wire = new LineBasicMaterial({ color: '#1b1c1e', transparent: true, opacity: 0.65 })
  const [wood, metal, white] = [[], [], []]
  for (let x = -200; x <= 200; x += 25) {
    wood.push(put(pipe(0.12, 0.19, 9.6), x, 4.6, z), put(box(0.14, 0.18, 2.8), x, 8.6, z), put(box(0.14, 0.18, 2), x, 7.7, z))
    metal.push(put(box(0.34, 0.9, 0.34), x + 0.25, 6.6, z))
    for (const [w, y] of [[-1.3, 8.82], [-0.6, 8.82], [0.6, 8.82], [1.3, 8.82], [-0.9, 7.92], [0.9, 7.92]]) {
      white.push(put(pipe(0.05, 0.07, 0.22, 8), x, y, z + w))
      if (x === 200) continue
      const sag = Array.from({ length: 17 }, (_, i) => new Vector3(x + (25 * i) / 16, y + 0.1 - Math.sin((Math.PI * i) / 16) * (0.7 + (w * 7 + y) % 0.3), z + w))
      scene.add(new Line(new BufferGeometry().setFromPoints(sag), wire))
    }
  }
  add(scene, wood, m.pole)
  add(scene, metal, m.steel)
  add(scene, white, m.frame, false)
}
