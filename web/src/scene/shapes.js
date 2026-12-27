// Shapes whose texture coordinates are in metres.
import { BoxGeometry, BufferGeometry, CylinderGeometry, Float32BufferAttribute } from 'three'

export function box(w, h, d) {
  const geometry = new BoxGeometry(w, h, d)
  const uv = geometry.attributes.uv
  const sides = [[d, h], [d, h], [w, d], [w, d], [w, h], [w, h]]
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * sides[i >> 2][0], uv.getY(i) * sides[i >> 2][1])
  return geometry
}

export function pipe(top, bottom, height, around = 12) {
  const geometry = new CylinderGeometry(top, bottom, height, around)
  const uv = geometry.attributes.uv
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * bottom * 6.28, uv.getY(i) * height)
  return geometry
}

// Pushes a cross-section along a track. profile: [[across, height], ...]
export function sweep(frames, profile, { flat = false } = {}) {
  const [positions, uvs, index] = [[], [], []]
  let run = 0
  for (let k = 1; k < profile.length; k++) {
    const [a, b] = [profile[k - 1], profile[k]]
    const width = Math.hypot(b[0] - a[0], b[1] - a[1])
    const first = positions.length / 3
    frames.forEach(({ point, side, along }) => {
      for (const [n, [across, height]] of [a, b].entries()) {
        const [x, z] = [point.x + side.x * across, point.z + side.z * across]
        positions.push(x, height, z)
        uvs.push(...(flat ? [x, z] : [along, run + n * width]))
      }
    })
    for (let i = 0; i < frames.length - 1; i++) {
      const p = first + i * 2
      index.push(p, p + 2, p + 1, p + 1, p + 2, p + 3)
    }
    run += width
  }
  const geometry = new BufferGeometry()
  geometry.setAttribute('position', new Float32BufferAttribute(positions, 3))
  geometry.setAttribute('uv', new Float32BufferAttribute(uvs, 2))
  geometry.setIndex(index)
  geometry.computeVertexNormals()
  return geometry
}
