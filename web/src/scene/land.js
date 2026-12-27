// Sky, grass, trees, and the tracks.
import {
  BackSide, Color, DoubleSide, InstancedBufferAttribute, InstancedBufferGeometry, InstancedMesh, MathUtils, Mesh, MeshBasicMaterial, MeshDepthMaterial,
  MeshStandardMaterial, Object3D, PlaneGeometry, RGBADepthPacking, SphereGeometry, Vector3,
} from 'three'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import { box, sweep } from './shapes'

const UP = new Vector3(0, 1, 0)
export const RAIL_TOP = 0.66
const GAUGE = 0.76 // from the middle of the track to a rail

function random(seed) {
  return () => {
    seed = (seed * 16807) % 2147483647
    return seed / 2147483647
  }
}

export function makeSky(picture) {
  // The picture shows the sky from just under the horizon up to 65 degrees.
  picture.repeat.x = -1
  const dome = new Mesh(new SphereGeometry(600, 48, 16, 0, Math.PI * 2, Math.PI * 0.14, Math.PI * 0.39), new MeshBasicMaterial({ map: picture, side: BackSide, fog: false, toneMapped: false, depthWrite: false }))
  dome.renderOrder = 1 // after everything solid, so that only the visible part of the sky is worked out
  dome.frustumCulled = false
  return dome
}

export function makeTracks(scene, material, routes) {
  const [beds, webs, tops, sleepers] = [[], [], [], []]
  for (const { path, from, to } of routes) {
    const length = path.getLength()
    const steps = Math.ceil((to - from) / 0.78)
    const frames = Array.from({ length: steps + 1 }, (_, i) => {
      const along = from + ((to - from) * i) / steps
      const u = MathUtils.clamp(along / length, 0, 1)
      const tangent = path.getTangentAt(u)
      return { along, point: path.getPointAt(u), side: new Vector3().crossVectors(UP, tangent).normalize(), angle: Math.atan2(-tangent.z, tangent.x) }
    })
    sleepers.push(...frames)
    beds.push(sweep(frames, [[-3.1, -0.05], [-2, 0.36], [2, 0.36], [3.1, -0.05]], { flat: true }))
    for (const x of [-GAUGE, GAUGE]) {
      const foot = [[x - 0.09, 0.46], [x - 0.09, 0.5], [x - 0.025, 0.52], [x - 0.025, 0.6], [x - 0.05, 0.62], [x - 0.05, RAIL_TOP]]
      webs.push(sweep(frames, foot), sweep(frames, foot.map(([a, y]) => [2 * x - a, y]).reverse()))
      tops.push(sweep(frames, [[x - 0.05, RAIL_TOP], [x + 0.05, RAIL_TOP]]))
    }
  }
  for (const [parts, look] of [[beds, material.ballast], [webs, material.rust], [tops, material.railTop]]) {
    const mesh = new Mesh(mergeGeometries(parts), look)
    mesh.receiveShadow = true
    scene.add(mesh)
  }
  const place = new Object3D()
  const next = random(7)
  const ties = new InstancedMesh(box(0.26, 0.2, 2.7), material.sleeper, sleepers.length)
  sleepers.forEach(({ point, angle }, i) => {
    place.position.set(point.x, 0.355 + next() * 0.012, point.z)
    place.rotation.set(0, angle + (next() - 0.5) * 0.03, 0)
    place.updateMatrix()
    ties.setMatrixAt(i, place.matrix)
  })
  ties.castShadow = ties.receiveShadow = true
  scene.add(ties)
  return sleepers.map((s) => s.point)
}

// Every fir is one picture that always turns to the viewer. In the shadow pass the viewer is the sun,
// so the shadows are right as well.
const TURN = `
  vec2 way = normalize(cameraPosition.xz - spot.xy);
  transformed = vec3(spot.x + way.y * position.x * spot.z, position.y * spot.z - spot.w, spot.y - way.x * position.x * spot.z);`
function turning(material, kinds) {
  material.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nattribute vec4 spot; attribute float kind;')
      .replace('#include <uv_vertex>', `#include <uv_vertex>\n#ifdef USE_MAP\n vMapUv.x = (vMapUv.x + kind) / ${kinds}.0;\n#endif\n#ifdef USE_NORMALMAP\n vNormalMapUv.x = (vNormalMapUv.x + kind) / ${kinds}.0;\n#endif`)
      .replace('#include <beginnormal_vertex>', 'vec2 facing = normalize(cameraPosition.xz - spot.xy);\nvec3 objectNormal = ' + (kinds > 1 ? 'vec3(facing.x, 0.0, facing.y);' : 'vec3(0.0, 1.0, 0.0);')) // grass is lit like the lawn it stands in
      .replace('#include <begin_vertex>', `vec3 transformed;${TURN}`)
  }
  return material
}

function cards(wide, high, spots) {
  const card = new PlaneGeometry(wide, high).translate(0, high / 2, 0)
  const geometry = new InstancedBufferGeometry()
  geometry.index = card.index
  for (const name of ['position', 'uv', 'normal']) geometry.setAttribute(name, card.attributes[name])
  geometry.setAttribute('spot', new InstancedBufferAttribute(new Float32Array(spots.flatMap((t) => [t.x, t.z, t.tall, t.sunk])), 4))
  geometry.setAttribute('kind', new InstancedBufferAttribute(new Float32Array(spots.map((t) => t.kind)), 1))
  return geometry
}

const HEIGHTS = [19.2, 19.2, 14.4, 14.4, 14.8]
export function makeForest(scene, { fir, fir_n: normalMap }, free, few) {
  const next = random(41)
  const trees = []
  const plant = (x, z, size = 1) => {
    const kind = Math.floor(next() * 4.4)
    const tall = HEIGHTS[kind] * size * (0.72 + next() * 0.5)
    trees.push({ x, z, tall, kind, sunk: tall * (0.16 + next() * 0.26) })
  }
  for (const [x, z, size] of [[-52, -32, 0.8], [-46, -36, 0.7], [-10, -33, 0.8], [-4, -37, 0.65], [2, -32, 0.6], [30, -35, 0.75], [44, -31, 0.7], [70, -30, 0.9], [80, 26, 0.8], [-94, 30, 0.8], [-86, -31, 0.8]]) plant(x, z, size)
  for (let i = 0; i < (few ? 170 : 340); i++) {
    const depth = next()
    plant(-190 + next() * 400, -40 - depth * 95, 0.75 + depth * 0.45)
  }
  for (let i = 0; i < (few ? 90 : 170); i++) plant(-260 + next() * 540, -140 - next() * 50, 1.35)
  for (let i = 0; i < (few ? 50 : 90); i++) plant(74 + next() * 90, -40 + next() * 130)
  // Soft edges need the far trees to be drawn first.
  const lawful = trees.filter(({ x, z }) => free(x, z, 5)).sort((a, b) => a.z - b.z - (a.x - b.x) * 0.3)
  const geometry = cards(0.5, 1, lawful)
  const look = turning(new MeshStandardMaterial({ map: fir, normalMap, roughness: 1, transparent: true, alphaTest: 0.06, color: '#bcd89c', envMapIntensity: 1.15 }), 5)
  const mesh = new Mesh(geometry, look)
  mesh.customDepthMaterial = turning(new MeshDepthMaterial({ depthPacking: RGBADepthPacking, map: fir, alphaTest: 0.35, side: DoubleSide }), 5)
  mesh.frustumCulled = false
  mesh.castShadow = true
  scene.add(mesh)
  return look
}

export function makeTufts(scene, { tuft }, free, count) {
  const next = random(99)
  const spots = []
  while (spots.length < count) {
    const [x, z] = [-84 + next() * 130, -30 + next() * 82]
    if (free(x, z, 2.9 + next() * next() * 2)) spots.push({ x, z, tall: 0.6 + next() ** 2 * 1.5, kind: 0, sunk: 0.04 + next() * 0.1 })
  }
  const look = turning(new MeshStandardMaterial({ map: tuft, roughness: 1, transparent: true, alphaTest: 0.06, color: new Color(1.75, 2.05, 1.05) }), 1) // brighter than the picture, which was taken in shade
  const mesh = new Mesh(cards(2, 0.5, spots.sort((a, b) => a.z - b.z)), look)
  mesh.frustumCulled = false
  mesh.receiveShadow = true
  mesh.renderOrder = 1
  scene.add(mesh)
}
