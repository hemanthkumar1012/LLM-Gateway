// A small railway yard, drawn with three.js. It knows nothing about the gateway:
// it gets signal colours and attempts, and moves trains.
import {
  AdditiveBlending, BoxGeometry, BufferGeometry, CanvasTexture, CircleGeometry, Color, ConeGeometry, CubicBezierCurve3, CurvePath, CylinderGeometry,
  DirectionalLight, DoubleSide, Float32BufferAttribute, Fog, Group, HemisphereLight, InstancedMesh, Line, LineBasicMaterial, LineCurve3, MathUtils, Mesh, MeshBasicMaterial,
  MeshLambertMaterial, Object3D, PCFShadowMap, PerspectiveCamera, PlaneGeometry, Scene, Sprite, SpriteMaterial, SRGBColorSpace, Vector3, WebGLRenderer,
} from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'

const START = -90 // the track begins out of sight, behind the first station
const JUNCTION = -16
const END = 60
const ROWS = [-14, 0, 14]
const MAIN = JUNCTION - START // distance along the track where the lines part
const CARS = 3
const CAR = 6.6
const TRAIN = CARS * (CAR + 0.5)
const HOLD = MAIN - TRAIN - 5 // trains wait here while another one uses the junction
const SIGNAL = MAIN + 25
const CLEAR = MAIN + TRAIN + 4 // the last car has left the junction
const SPEED = 27
const TO_JUNCTION = 1.6 // seconds from the first station to the junction
const LONGEST_QUEUE = 10 // what is shown should not be much older than the traffic
const UP = new Vector3(0, 1, 0)

// Camera places: [position, point it looks at]. Wide screens see the yard from the side, phones along the track.
const views = {
  wide: [[[-22, 25, 92], [5, 18.5, 0]], [[-38, 9, 23], [2, 3.5, -3]], [[-46, 11, 26], [-24, 5.5, -8]], [[-66, 9, 36], [-36, 1, 4]]],
  tall: [[[-112, 44, 0], [6, 17, 0]], [[-52, 24, 14], [6, -2, 0]], [[-52, 13, 25], [-22, -1, -7]], [[-78, 17, 30], [-42, -3, 4]]],
}

const palettes = {
  light: { ground: '#bccbca', ballast: '#a7b7b8', sleeper: '#6d7a83', rail: '#3b4a63', wall: '#f4f8f8', dark: '#14213a', tree: '#8fa9a4', glass: '#26375a', body: '#ffffff', sky: 2.1, sun: 2.3, lamp: 0.75 },
  dark: { ground: '#22365a', ballast: '#2c426a', sleeper: '#0f1a2e', rail: '#6d82a8', wall: '#2c3e60', dark: '#0a1222', tree: '#1b3044', glass: '#ffd58a', body: '#dbe5f5', sky: 0.75, sun: 0.55, lamp: 1 },
}

function trackTo(z) {
  const path = new CurvePath()
  const at = (x, zz) => new Vector3(x, 0, zz)
  path.add(new LineCurve3(at(START, 0), at(JUNCTION, 0)))
  if (z === 0) path.add(new LineCurve3(at(JUNCTION, 0), at(END, 0)))
  else {
    path.add(new CubicBezierCurve3(at(JUNCTION, 0), at(JUNCTION + 11, 0), at(JUNCTION + 13, z), at(10, z)))
    path.add(new LineCurve3(at(10, z), at(END, z)))
  }
  path.arcLengthDivisions = 400
  return path
}

function glowTexture() {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 64
  const c = canvas.getContext('2d')
  const g = c.createRadialGradient(32, 32, 0, 32, 32, 32)
  g.addColorStop(0, 'rgba(255,255,255,1)')
  g.addColorStop(0.25, 'rgba(255,255,255,.45)')
  g.addColorStop(1, 'rgba(255,255,255,0)')
  c.fillStyle = g
  c.fillRect(0, 0, 64, 64)
  return new CanvasTexture(canvas)
}

function signTexture(text) {
  const canvas = document.createElement('canvas')
  canvas.width = 512
  canvas.height = 96
  const c = canvas.getContext('2d')
  c.fillStyle = '#14213a'
  c.fillRect(0, 0, 512, 96)
  c.fillStyle = '#fff'
  c.font = "800 62px 'Overpass Variable', sans-serif"
  c.textAlign = 'center'
  c.textBaseline = 'middle'
  c.fillText(text, 256, 53)
  const texture = new CanvasTexture(canvas)
  texture.colorSpace = SRGBColorSpace
  texture.anisotropy = 4
  return texture
}

export function createYard(canvas, { onFrame, onArrive }) {
  const renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'low-power' })
  const small = Math.min(window.innerWidth, window.innerHeight) < 600
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, small ? 1.5 : 1.75))
  renderer.shadowMap.enabled = !small
  renderer.shadowMap.type = PCFShadowMap

  const scene = new Scene()
  scene.fog = new Fog('#fff', 70, 190)
  const camera = new PerspectiveCamera(34, 1, 1, 400)
  const paint = {} // one material for each named colour, so that a theme change is one assignment
  for (const name of ['ground', 'ballast', 'sleeper', 'rail', 'wall', 'dark', 'tree', 'body']) paint[name] = new MeshLambertMaterial()
  paint.glass = new MeshLambertMaterial()
  paint.ballast.side = DoubleSide
  const glow = glowTexture()
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches

  const add = (geometry, material, x = 0, y = 0, z = 0, parent = scene) => {
    const mesh = new Mesh(geometry, material)
    mesh.position.set(x, y, z)
    mesh.castShadow = mesh.receiveShadow = true
    parent.add(mesh)
    return mesh
  }
  const lamp = (color, size, parent = scene) => {
    const sprite = new Sprite(new SpriteMaterial({ map: glow, color, blending: AdditiveBlending, depthWrite: false, transparent: true, fog: false }))
    sprite.scale.setScalar(size)
    parent.add(sprite)
    return sprite
  }

  // ---- light and ground
  const sky = new HemisphereLight('#ffffff', '#93a8b0')
  const sun = new DirectionalLight('#fff4e0')
  sun.position.set(-50, 70, 45)
  sun.castShadow = true
  Object.assign(sun.shadow.camera, { left: -95, right: 75, top: 60, bottom: -60, near: 10, far: 220 })
  sun.shadow.mapSize.set(2048, 2048)
  sun.shadow.normalBias = 0.12
  scene.add(sky, sun)
  const ground = add(new PlaneGeometry(700, 500), paint.ground)
  ground.rotation.x = -Math.PI / 2
  ground.castShadow = false

  // ---- track
  const paths = ROWS.map(trackTo)
  const siding = new CurvePath()
  siding.add(new LineCurve3(new Vector3(-66, 0, 7), new Vector3(-40, 0, 7)))
  siding.add(new CubicBezierCurve3(new Vector3(-40, 0, 7), new Vector3(-30, 0, 7), new Vector3(-28, 0, 0), new Vector3(-18, 0, 0)))
  const backTrack = new LineCurve3(new Vector3(-90, 0, -24), new Vector3(90, 0, -24))

  const sleepers = []
  function layTrack(path, from, to) {
    const length = path.getLength()
    const steps = Math.ceil((to - from) / 1.4)
    const frames = Array.from({ length: steps + 1 }, (_, i) => {
      const u = MathUtils.clamp((from + ((to - from) * i) / steps) / length, 0, 1)
      const tangent = path.getTangentAt(u)
      return { point: path.getPointAt(u), side: new Vector3().crossVectors(UP, tangent).normalize(), angle: Math.atan2(-tangent.z, tangent.x) }
    })
    sleepers.push(...frames)
    ribbon(frames, 0, 2.5, 0.06, paint.ballast, false)
    for (const offset of [-0.85, 0.85]) ribbon(frames, offset, 0.13, 0.42, paint.rail, true)
  }
  // A flat strip along the track. Rails also get their two sides.
  function ribbon(frames, offset, half, y, material, sides) {
    const strips = sides ? [[-half, y, half, y], [half, y, half, 0.1], [-half, 0.1, -half, y]] : [[-half, y, half, y]]
    const positions = []
    for (const [a, ya, b, yb] of strips) {
      for (let i = 1; i < frames.length; i++) {
        const corner = (f, across, height) => [f.point.x + f.side.x * (offset + across), height, f.point.z + f.side.z * (offset + across)]
        const [p, q] = [frames[i - 1], frames[i]]
        const [a1, b1, a2, b2] = [corner(p, a, ya), corner(p, b, yb), corner(q, a, ya), corner(q, b, yb)]
        positions.push(...a1, ...b1, ...a2, ...b1, ...b2, ...a2)
      }
    }
    const geometry = new BufferGeometry()
    geometry.setAttribute('position', new Float32BufferAttribute(positions, 3))
    geometry.computeVertexNormals()
    const mesh = add(geometry, material)
    mesh.castShadow = false
  }
  layTrack(paths[1], 0, paths[1].getLength())
  for (const i of [0, 2]) layTrack(paths[i], MAIN, paths[i].getLength())
  layTrack(siding, 0, siding.getLength())
  layTrack(backTrack, 0, 180)
  const place = new Object3D()
  const ties = new InstancedMesh(new BoxGeometry(0.55, 0.22, 3.6), paint.sleeper, sleepers.length)
  sleepers.forEach(({ point, angle }, i) => {
    place.position.set(point.x, 0.14, point.z)
    place.rotation.set(0, angle, 0)
    place.updateMatrix()
    ties.setMatrixAt(i, place.matrix)
  })
  ties.receiveShadow = true
  scene.add(ties)

  // ---- stations: a glass roof over the track, in the colour of the line
  function station(x, z, length, material) {
    const roof = add(new CylinderGeometry(6, 6, length, 28, 1, true, 0, Math.PI), material, x, 1.6, z)
    roof.rotation.set(0, 0, Math.PI / 2)
    roof.rotation.order = 'ZXY'
    const ribs = Array.from({ length: 5 }, (_, i) => new CylinderGeometry(6.18, 6.18, 0.45, 28, 1, true, 0, Math.PI).translate(0, (i / 4 - 0.5) * (length - 0.45), 0))
    const rib = add(mergeGeometries(ribs), paint.wall, x, 1.6, z)
    rib.rotation.copy(roof.rotation)
    for (const side of [-1, 1]) {
      add(new BoxGeometry(length, 1.8, 0.5), paint.wall, x, 0.8, z + side * 6)
      add(new BoxGeometry(length, 0.8, 2.4), paint.ballast, x, 0.4, z + side * 3.9)
    }
  }
  const terminals = ROWS.map((z) => {
    const material = new MeshLambertMaterial({ side: DoubleSide })
    station(45, z, 18, material)
    const inside = new MeshBasicMaterial({ fog: true })
    const back = add(new CircleGeometry(5.8, 28, 0, Math.PI), inside, 53.8, 1.6, z)
    back.rotation.y = -Math.PI / 2
    back.castShadow = false
    const light = lamp('#ffffff', 26)
    light.position.set(40, 4.5, z)
    return { material, inside, light, color: new Color(), power: 1, wanted: 1 }
  })
  const home = new MeshLambertMaterial({ side: DoubleSide })
  station(-71, 0, 16, home)

  // ---- signals
  const signals = ROWS.map((z) => {
    const x = 9.5
    add(new CylinderGeometry(0.16, 0.2, 6.4, 8), paint.dark, x, 3.2, z - 3.2)
    add(new RoundedBoxGeometry(0.7, 3, 1.5, 3, 0.3), paint.dark, x, 7, z - 3.2)
    const lights = ['#ff4a3d', '#ffb52e', '#25e08a'].map((color, i) => {
      const bulb = add(new CylinderGeometry(0.36, 0.36, 0.12, 14), new MeshBasicMaterial({ color }), x - 0.4, 7.9 - i * 0.9, z - 3.2)
      bulb.rotation.z = Math.PI / 2
      bulb.castShadow = false
      const halo = lamp(color, 4.6)
      halo.position.set(x - 0.7, 7.9 - i * 0.9, z - 3.2)
      return { bulb, halo, color: new Color(color) }
    })
    return { lights, state: '' }
  })

  // ---- the signal box is the gateway
  const box = new Group()
  box.position.set(-25, 0, -10)
  scene.add(box)
  add(new BoxGeometry(9, 4.6, 5.4), paint.wall, 0, 2.3, 0, box)
  add(new BoxGeometry(10, 0.4, 6.4), paint.dark, 0, 4.7, 0, box)
  add(new BoxGeometry(9.4, 2.7, 5.8), paint.glass, 0, 6.2, 0, box)
  const frames = []
  for (let x = -4.7; x <= 4.8; x += 1.88) frames.push(new BoxGeometry(0.22, 2.8, 6).translate(x, 6.2, 0))
  add(mergeGeometries(frames), paint.wall, 0, 0, 0, box)
  add(new BoxGeometry(11.4, 0.5, 7.8), paint.dark, 0, 7.8, 0, box)
  add(new BoxGeometry(8, 1.1, 5), paint.dark, 0, 8.5, 0, box)
  add(new CylinderGeometry(0.1, 0.1, 5, 6), paint.dark, 3.4, 11, 0, box)
  add(new PlaneGeometry(7.4, 1.4), new MeshBasicMaterial({ map: signTexture('LLM Gateway') }), 0, 2.6, 2.74, box).castShadow = false
  const boxLight = lamp('#ffd58a', 22, box)
  boxLight.position.set(0, 6.4, 3.4)

  // ---- poles, wires and trees
  const wire = new LineBasicMaterial({ transparent: true, opacity: 0.5 })
  const poles = []
  for (let x = -100; x <= 100; x += 20) {
    poles.push(new CylinderGeometry(0.13, 0.17, 9, 6).translate(x, 4.5, 0), new BoxGeometry(0.2, 0.2, 2.6).translate(x, 8.2, 0))
    if (x === 100) break
    for (const z of [-1.1, 1.1]) {
      const sag = Array.from({ length: 13 }, (_, i) => new Vector3(x + (20 * i) / 12, 8.3 - Math.sin((Math.PI * i) / 12) * 0.9, z - 19))
      scene.add(new Line(new BufferGeometry().setFromPoints(sag), wire))
    }
  }
  add(mergeGeometries(poles.map((g) => g.toNonIndexed())), paint.dark, 0, 0, -19)
  const spots = [[-52, -36, 1.3], [-46, -41, 1], [-10, -38, 1.5], [-3, -42, 1.1], [3, -36, 0.9], [36, -39, 1.4], [44, -35, 1], [52, -41, 1.2], [70, -34, 1.5], [78, -8, 1.2], [80, 12, 1], [-86, -34, 1.4], [-94, 26, 1.2], [20, -45, 1.2], [66, 26, 1.1], [-70, -44, 1.6]]
  const forest = new InstancedMesh(mergeGeometries([new ConeGeometry(3, 7, 7).translate(0, 5, 0), new ConeGeometry(2.2, 5.5, 7).translate(0, 8.4, 0)]), paint.tree, spots.length)
  spots.forEach(([x, z, size], i) => {
    place.position.set(x, 0, z)
    place.rotation.set(0, i, 0)
    place.scale.setScalar(size)
    place.updateMatrix()
    forest.setMatrixAt(i, place.matrix)
  })
  forest.castShadow = true
  scene.add(forest)

  // ---- trains
  const shapes = {
    body: new RoundedBoxGeometry(CAR, 2.5, 2.7, 3, 0.45).translate(0, 2.2, 0),
    band: new BoxGeometry(CAR + 0.04, 0.55, 2.76).translate(0, 1.5, 0),
    glass: new BoxGeometry(CAR - 1.1, 0.75, 2.78).translate(0, 2.55, 0),
    under: new BoxGeometry(CAR - 1.2, 0.7, 2).translate(0, 0.75, 0),
  }
  function buildTrain(color) {
    const band = new MeshLambertMaterial({ color })
    const cars = Array.from({ length: CARS }, () => {
      const car = new Group()
      add(shapes.body, paint.body, 0, 0, 0, car)
      add(shapes.band, band, 0, 0, 0, car)
      add(shapes.glass, paint.glass, 0, 0, 0, car)
      add(shapes.under, paint.dark, 0, 0, 0, car)
      scene.add(car)
      return car
    })
    const head = lamp('#fff2c8', 7, cars[0])
    head.position.set(CAR / 2 + 0.3, 1.7, 0)
    return { cars, band, head }
  }
  const point = new Vector3()
  const tangent = new Vector3()
  function putTrain(train, path, s, hide) {
    const length = path.getLength()
    train.cars.forEach((car, i) => {
      const u = MathUtils.clamp((s - CAR / 2 - i * (CAR + 0.5)) / length, 0, 1)
      path.getPointAt(u, point)
      path.getTangentAt(u, tangent)
      car.position.set(point.x, 0.25, point.z)
      car.rotation.y = Math.atan2(-tangent.z, tangent.x)
      car.visible = !hide || (point.x > -70 && point.x < 46)
    })
  }
  const parked = buildTrain('#2b50d8')
  putTrain(parked, siding, TRAIN + 3)
  parked.head.visible = false

  const spare = []
  const trains = []
  const queue = []
  const pulses = []
  let headlight = 0.3
  let junction = null // the train that may use the junction now

  function plan(run) {
    const steps = []
    for (const { line, outcome } of run.attempts) {
      if (line < 0 || outcome === 'breaker_open' || outcome === 'busy') continue
      if (outcome === 'ok') return [...steps, { line, to: paths[line].getLength(), arrived: true }]
      steps.push({ line, to: SIGNAL, wait: 0.35, stopped: true }, { line, to: MAIN - 1, wait: 0 })
    }
    const last = steps.at(-1)?.line
    return last === undefined ? [] : [...steps, { line: last, to: 18, lost: true }]
  }

  function depart(run) {
    const steps = plan(run)
    if (!steps.length) return
    const looks = spare.pop() ?? buildTrain('#ffffff')
    looks.band.color.copy(inkColor)
    looks.head.material.opacity = headlight
    trains.push({ ...looks, run, steps, s: 20, v: 0, waited: 0 })
  }

  // Seconds until a train has left the junction. A train that turns back at a red signal needs longer.
  function timeToClear(train) {
    let { s } = train
    let seconds = 0
    for (const step of train.steps) {
      if (step.arrived || step.lost) return seconds + Math.max(0, (step.arrived ? CLEAR : step.to) - s) / SPEED
      seconds += Math.abs(step.to - s) / SPEED + 0.8 + (step.wait ?? 0) // braking and starting again
      s = step.to
    }
    return seconds
  }

  function drive(train, dt, ahead, hurry) {
    const step = train.steps[0]
    let goal = step.to
    // The rule of every real railway: one train in the junction at a time.
    if (train.s <= HOLD + 0.1 && goal > HOLD) {
      if (!junction) junction = train
      if (junction !== train) goal = HOLD
    }
    if (ahead && ahead.s < MAIN + TRAIN) goal = Math.min(goal, Math.max(train.s, ahead.s - TRAIN - 3))
    const distance = goal - train.s
    const brake = 34
    const wanted = Math.sign(distance) * Math.min(hurry ? 40 : SPEED, Math.sqrt(2 * brake * Math.abs(distance)))
    train.v += MathUtils.clamp(wanted - train.v, -brake * 1.6 * dt, brake * dt)
    train.s += Math.abs(train.v * dt) > Math.abs(distance) ? distance : train.v * dt
    if (junction === train && step.arrived && train.s > CLEAR) junction = null
    if (goal === step.to && Math.abs(step.to - train.s) < 0.3) {
      train.waited += dt
      if (train.waited >= (step.wait ?? 0)) {
        train.waited = 0
        train.steps.shift()
      }
    }
    if (step.to > MAIN && train.s > MAIN - 8) train.band.color.lerp(terminals[step.line].color, 1 - Math.exp(-9 * dt))
    putTrain(train, paths[step.line], train.s, true)
    if (train.steps.length) return true
    if (junction === train) junction = null
    train.cars.forEach((car) => { car.visible = false })
    spare.push({ cars: train.cars, band: train.band, head: train.head })
    if (step.arrived) sendPulse(step.line)
    onArrive?.(train.run)
    return false
  }

  // The answer travels back as light.
  function sendPulse(line) {
    const sprite = lamp(terminals[line].color.clone().lerp(new Color('#fff'), 0.35), 9)
    pulses.push({ sprite, line, s: paths[line].getLength() - 14 })
  }

  // ---- look
  let palette = palettes.light
  const inkColor = new Color()
  const lampOn = new Color('#fff3d6')
  const lampOff = new Color('#101a2d')
  const grey = new Color('#6b7787')

  function setTheme(theme) {
    palette = palettes[theme]
    const css = getComputedStyle(document.documentElement)
    for (const name of Object.keys(paint)) paint[name].color.set(palette[name])
    paint.glass.emissive.set(theme === 'dark' ? '#ffbf5e' : '#000')
    paint.glass.emissiveIntensity = theme === 'dark' ? 0.75 : 0
    scene.fog.color.set(css.getPropertyValue('--panel').trim())
    inkColor.set(theme === 'dark' ? '#8ea3c8' : '#14213a')
    home.color.set(theme === 'dark' ? '#51658c' : '#7f92a3')
    wire.color.set(palette.dark)
    sky.intensity = palette.sky
    sun.intensity = palette.sun
    sun.color.set(theme === 'dark' ? '#9db7ff' : '#fff4e0')
    terminals.forEach((t, i) => t.color.set(css.getPropertyValue(`--line-${i + 1}`).trim()))
    boxLight.material.opacity = theme === 'dark' ? 0.55 : 0
    parked.band.color.set(css.getPropertyValue('--line-4').trim())
    headlight = theme === 'dark' ? 0.9 : 0.16
    for (const t of [...trains, ...spare]) t.head.material.opacity = headlight
    dirty = true
  }

  function setLines(lines) {
    lines.forEach(({ breaker, working }, i) => {
      signals[i].state = breaker
      terminals[i].wanted = working ? 1 : 0
    })
    dirty = true
  }

  function paintLines(dt) {
    terminals.forEach((t) => {
      t.power = MathUtils.damp(t.power, t.wanted, 4, dt)
      t.material.color.copy(grey).lerp(t.color, 0.25 + 0.75 * t.power)
      t.inside.color.copy(lampOff).lerp(lampOn, t.power * 0.95)
      t.light.material.color.copy(lampOn)
      t.light.material.opacity = t.power * (palette === palettes.dark ? 0.4 : 0.12)
    })
    signals.forEach(({ lights, state }) => {
      const lit = { open: 0, half_open: 1, closed: 2 }[state]
      lights.forEach(({ bulb, halo, color }, i) => {
        bulb.material.color.copy(color).multiplyScalar(i === lit ? 1 : 0.14)
        halo.material.opacity = i === lit ? palette.lamp : 0
      })
    })
  }

  // ---- camera
  let chapter = 0
  let seen = 0
  let opening = still ? 1 : 0
  const pointer = { x: 0, y: 0, sx: 0, sy: 0 }
  const from = new Vector3()
  const to = new Vector3()
  const other = new Vector3()
  function aim(dt, now) {
    const set = camera.aspect < 0.85 ? views.tall : views.wide
    seen = still ? Math.round(chapter) : MathUtils.damp(seen, chapter, 5, dt)
    const i = Math.min(set.length - 2, Math.floor(seen))
    const t = MathUtils.smoothstep(seen - i, 0, 1)
    from.fromArray(set[i][0]).lerp(other.fromArray(set[i + 1][0]), t)
    to.fromArray(set[i][1]).lerp(other.fromArray(set[i + 1][1]), t)
    if (camera.aspect >= 0.85 && camera.aspect < 1.75) from.sub(to).multiplyScalar(Math.min(1.7, 1.75 / camera.aspect)).add(to)
    if (!still) {
      opening = Math.min(1, opening + dt / 3.4)
      const rise = (1 - opening) ** 3
      from.x -= 34 * rise
      from.y -= from.y * 0.72 * rise
      from.z -= 38 * rise * (camera.aspect < 0.85 ? 0 : 1)
      pointer.sx = MathUtils.damp(pointer.sx, pointer.x, 2.5, dt)
      pointer.sy = MathUtils.damp(pointer.sy, pointer.y, 2.5, dt)
      from.x += pointer.sx * 4 + Math.sin(now / 5200) * 0.8
      from.y += pointer.sy * -2 + Math.sin(now / 6900) * 0.4
    }
    camera.position.copy(from)
    camera.lookAt(to)
  }

  // Where to put the labels, in CSS pixels.
  const anchor = new Vector3()
  function project(x, y, z) {
    anchor.set(x, y, z).project(camera)
    return { x: ((anchor.x + 1) / 2) * canvas.clientWidth, y: ((1 - anchor.y) / 2) * canvas.clientHeight, visible: anchor.z < 1 }
  }

  let frame = 0
  let last = 0
  let dirty = true
  let sinceDeparture = 9
  function advance(dt, now) {
    sinceDeparture += dt
    const hurry = queue.length > 2
    // A train leaves when it can run through. It waits in the station, never on the open track.
    const road = trains.every((t) => t.s > 20 + TRAIN + 4 && timeToClear(t) < TO_JUNCTION)
    if (queue.length && sinceDeparture > (hurry ? 0.5 : 1) && road) {
      sinceDeparture = 0
      depart(queue.shift())
    }
    for (let i = 0; i < trains.length; i++) {
      if (!drive(trains[i], dt, trains[i - 1], hurry)) trains.splice(i--, 1)
    }
    for (let i = pulses.length - 1; i >= 0; i--) {
      const p = pulses[i]
      p.s -= 95 * dt
      if (p.s < 26) {
        scene.remove(p.sprite)
        p.sprite.material.dispose()
        pulses.splice(i, 1)
        continue
      }
      paths[p.line].getPointAt(p.s / paths[p.line].getLength(), point)
      p.sprite.position.set(point.x, 1.4, point.z)
    }
    paintLines(dt)
    aim(dt, now)
  }
  function draw(now) {
    const dt = Math.min(0.05, (now - last) / 1000)
    last = now
    if (!still || dirty) {
      dirty = false
      advance(still ? 10 : dt, now)
      renderer.render(scene, camera)
      onFrame?.(project)
    }
    frame = requestAnimationFrame(draw)
  }

  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas
    if (!w || !h) return
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    scene.fog.far = w / h < 0.85 ? 330 : 190
    dirty = true
  }

  return {
    setTheme,
    setLines,
    resize,
    // attempts: [{ line: 0..2, outcome }]
    send(run) {
      if (still) onArrive?.(run) // no moving trains for people who asked for less motion
      else {
        queue.push(run)
        if (queue.length > LONGEST_QUEUE) onArrive?.(queue.shift())
      }
    },
    look(value) { chapter = value; dirty = true },
    point(x, y) { Object.assign(pointer, { x, y }) },
    start() { if (!frame) { last = performance.now(); frame = requestAnimationFrame(draw) } },
    stop() { cancelAnimationFrame(frame); frame = 0 },
    // Moves the scene by hand, for screenshots.
    step(seconds) { for (let t = 0; t < seconds; t += 0.04) advance(0.04, t * 1000); renderer.render(scene, camera); onFrame?.(project) },
    dispose() {
      cancelAnimationFrame(frame)
      renderer.dispose()
      scene.traverse((o) => { o.geometry?.dispose(); [o.material].flat().forEach((m) => m?.dispose()) })
    },
  }
}
