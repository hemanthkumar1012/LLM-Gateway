// One car of a modern electric train. The nose looks along +x; the second car is turned around.
import { BoxGeometry, BufferGeometry, CylinderGeometry, Float32BufferAttribute, Group, Mesh, MeshStandardMaterial, PlaneGeometry, SphereGeometry } from 'three'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'

export const CAR = 10.15
export const BOGIE = 3.3 // from the middle of the car to a bogie
const [HIGH, FLOOR] = [3.72, 0.62]
const NOSE = 2.5

// Half of the outline, from the bottom to the middle of the roof: [out, up, what is painted from here to the next point]
const outline = [
  [1.18, FLOOR, 'skirt'], [1.32, 0.8, 'band'], [1.38, 1.05, 'body'], [1.42, 1.5, 'body'], [1.42, 1.86, 'glass'], [1.4, 2.2, 'glass'],
  [1.36, 2.55, 'glass'], [1.31, 2.84, 'body'], [1.2, 3.18, 'body'], [1, 3.45, 'roof'], [0.7, 3.62, 'roof'], [0.35, 3.7, 'roof'], [0, HIGH, 'roof'],
]
const top = outline.length - 1
const ring = [
  ...outline.map(([z, y, look]) => ({ z, y, look })),
  ...outline.slice(0, top).reverse().map(([z, y], i) => ({ z: -z, y, look: outline[Math.max(0, top - 2 - i)][2] })),
]
const looks = ['skirt', 'band', 'body', 'glass', 'roof', 'screen']

function shell() {
  const back = -CAR / 2
  const front = CAR / 2
  const rows = [back, back + 0.02]
  for (let x = back + 0.6; x < front - NOSE; x += 0.8) rows.push(x)
  for (let i = 0; i <= 12; i++) rows.push(front - NOSE + NOSE * Math.sin((Math.PI / 2) * (i / 12)))
  const positions = []
  const groups = Object.fromEntries(looks.map((name) => [name, []]))
  rows.forEach((x) => {
    const t = Math.max(0, (x - front + NOSE) / NOSE)
    const [thin, low] = [1 - 0.32 * t ** 3 - 0.2 * t ** 12, 1 - 0.48 * t ** 2.1 - 0.12 * t ** 12]
    for (const { z, y } of ring) positions.push(x, FLOOR + 0.02 * t + (y - FLOOR) * low, z * thin)
  })
  const n = ring.length
  rows.slice(1).forEach((x, i) => {
    const t = Math.max(0, (x - front + NOSE) / NOSE)
    for (let k = 0; k < n - 1; k++) {
      let look = ring[k].look
      const y = (ring[k].y + ring[k + 1].y) / 2
      if (t > 0.3 && y > 2.2) look = 'screen'
      if (t > 0.95 && y > 1.3) look = 'body'
      const [a, b] = [i * n + k, (i + 1) * n + k]
      groups[look].push(a, b, a + 1, b, b + 1, a + 1)
    }
  })
  const last = (rows.length - 1) * n
  const tip = positions.length / 3
  positions.push(front + 0.04, FLOOR + 0.5, 0)
  for (let k = 0; k < n; k++) groups[k < 1 || k > n - 3 ? 'skirt' : 'body'].push(last + k, tip, last + ((k + 1) % n))
  const geometry = new BufferGeometry()
  geometry.setAttribute('position', new Float32BufferAttribute(positions, 3))
  const index = []
  looks.forEach((name, i) => {
    geometry.addGroup(index.length, groups[name].length, i)
    index.push(...groups[name])
  })
  geometry.setIndex(index)
  geometry.computeVertexNormals()
  return geometry
}

const at = (geometry, x, y, z) => geometry.translate(x, y, z)
const block = (w, h, d, x, y, z) => at(new BoxGeometry(w, h, d), x, y, z)

let parts
function makeParts() {
  const bogie = (x) => [
    block(2.5, 0.22, 2.1, x, 0.5, 0), block(2.7, 0.2, 0.12, x, 0.42, 1), block(2.7, 0.2, 0.12, x, 0.42, -1),
    ...[-0.85, 0.85].flatMap((w) => [at(new CylinderGeometry(0.4, 0.4, 0.12, 24).rotateX(Math.PI / 2), x + w, 0.4, 0.76), at(new CylinderGeometry(0.4, 0.4, 0.12, 24).rotateX(Math.PI / 2), x + w, 0.4, -0.76)]),
  ]
  const doors = [-3.2, 0.1].flatMap((x) => [1, -1].map((s) => [x, s]))
  const lean = (geometry, s) => geometry.rotateX(s * -0.045)
  return {
    shell: shell(),
    under: mergeGeometries([...bogie(-BOGIE), ...bogie(BOGIE), block(2.6, 0.45, 1.9, 0, 0.42, 0), block(0.5, 2.5, 2.1, -CAR / 2 - 0.2, 2, 0)]),
    door: mergeGeometries(doors.map(([x, s]) => at(lean(new BoxGeometry(1.3, 2.12, 0.05), s), x, 1.93, s * 1.385))),
    pane: mergeGeometries(doors.flatMap(([x, s]) => [-0.31, 0.31].map((w) => at(lean(new BoxGeometry(0.42, 1.15, 0.06), s), x + w, 2.28, s * 1.377)))),
    gap: mergeGeometries([...doors.flatMap(([x, s]) => [-0.66, 0, 0.66].map((w) => at(lean(new BoxGeometry(0.025, 2.14, 0.065), s), x + w, 1.93, s * 1.385))),
      ...[-4.6, -1.55, 1.75].flatMap((x) => [1, -1].map((s) => at(lean(new BoxGeometry(0.05, 0.98, 0.04), s), x, 2.35, s * 1.385)))]),
    shade: new PlaneGeometry(CAR * 1.12, 4.6).rotateX(-Math.PI / 2),
    roof: mergeGeometries([block(2.6, 0.26, 1.5, -2.6, 3.78, 0), block(1.6, 0.22, 1.3, 1.2, 3.77, 0), block(0.1, 0.3, 1.2, -0.5, 3.8, 0)]),
    lamps: mergeGeometries([1, -1].map((s) => at(new SphereGeometry(1, 16, 10).scale(0.06, 0.07, 0.24).rotateY(s * -0.55), CAR / 2 - 0.2, 1.08, s * 0.86))),
  }
}

export function makeCar(material, band, lamp) {
  parts ??= makeParts()
  const car = new Group()
  const add = (geometry, look, shadow = false) => {
    const mesh = new Mesh(geometry, look)
    mesh.castShadow = shadow
    mesh.receiveShadow = true
    car.add(mesh)
  }
  add(parts.shell, [material.steel, band, material.paint, material.trainGlass, material.roofGrey, material.glass], true)
  add(parts.under, material.rubber, true)
  add(parts.door, material.door)
  add(parts.pane, material.trainGlass)
  add(parts.gap, material.rubber)
  add(parts.roof, material.roofGrey, true)
  add(parts.lamps, lamp)
  const shade = new Mesh(parts.shade, material.shade) // hardly any light gets under a train
  shade.position.y = -0.2
  car.add(shade)
  return car
}

export const makeLamp = () => new MeshStandardMaterial({ color: '#ffffff', emissive: '#fff4de', emissiveIntensity: 1.5 })
export function forgetCar() {
  parts = null
}
