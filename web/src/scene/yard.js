// A small railway yard, drawn with three.js. It knows nothing about the gateway:
// it gets signal colours and attempts, and moves trains.
import {
  AdditiveBlending, ACESFilmicToneMapping, CanvasTexture, Color, CubicBezierCurve3, CurvePath, DirectionalLight, Fog, LineCurve3, MathUtils, Mesh,
  MeshStandardMaterial, PCFShadowMap, PerspectiveCamera, PlaneGeometry, PointLight, Scene, Sprite, SpriteMaterial, Vector3, WebGLRenderer,
} from 'three'
import { makePoles, makeSignal, makeSignalBox, makeStation } from './buildings'
import { makeForest, makeSky, makeTracks, makeTufts, RAIL_TOP } from './land'
import { loadPictures, makeMaterials } from './materials'
import { BOGIE, CAR, forgetCar, makeCar, makeLamp } from './train'

const START = -90 // the track begins out of sight, behind the first station
const JUNCTION = -16
const END = 60
const ROWS = [-14, 0, 14]
const MAIN = JUNCTION - START // distance along the track where the lines part
const CARS = 2
const TRAIN = CARS * (CAR + 0.5)
const HOLD = MAIN - TRAIN - 5 // trains wait here while another one uses the junction
const SIGNAL = MAIN + 25
const CLEAR = MAIN + TRAIN + 4 // the last car has left the junction
const SPEED = 27
const TO_JUNCTION = 1.6 // seconds from the first station to the junction
const MOST_PIXELS = 1.4e6 // about a laptop screen; more is hardly visible behind the glass, but costs a lot
const LONGEST_QUEUE = 10 // what is shown should not be much older than the traffic

// Camera places: [position, point it looks at]. Wide screens see the yard from the side, phones along the track.
const views = {
  wide: [[[-22, 12, 84], [4, 18.6, 0]], [[-40, 7, 24], [2, 4.4, -3]], [[-47, 8, 23], [-24, 6, -8]], [[-68, 7, 33], [-36, 2.6, 2]]],
  tall: [[[-104, 23, 8], [6, 14.5, 0]], [[-52, 17, 14], [6, 3, 0]], [[-52, 11, 23], [-22, 3, -7]], [[-80, 13, 28], [-42, 1, 2]]],
}

// The same place by day and by night. `haze` is the colour of the far distance, `sky` dims the photograph of the sky.
const times = {
  light: { haze: '#b9c1c4', sky: '#ffffff', sun: '#ffdcae', sunlight: 5.2, air: 0.8, exposure: 0.95, room: 0.05, hall: 0.35, halo: 0.55, head: 0.35 },
dark: { haze: '#374459', sky: '#3c4a66', sun: '#a9c2f0', sunlight: 0.75, air: 0.2, exposure: 1.15, room: 0.75, hall: 1.2, halo: 0.9, head: 1 },
}

function trackTo(z) {
  const path = new CurvePath()
  const at = (x, zz) => new Vector3(x, 0, zz)
  path.add(new LineCurve3(at(START, 0), at(JUNCTION, 0)))
  if (z === 0) path.add(new LineCurve3(at(JUNCTION, 0), at(END, 0)))
  else {
    path.add(new CubicBezierCurve3(at(JUNCTION, 0), at(JUNCTION + 10, 0), at(0, z), at(10, z)))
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

export async function createYard(canvas, names, { onFrame, onArrive, onSlow, place = () => 0 }) {
  const renderer = new WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true, powerPreference: 'high-performance' })
  const pictures = await loadPictures(Math.min(8, renderer.capabilities.getMaxAnisotropy()))
  const small = Math.min(window.innerWidth, window.innerHeight) < 600
  let sharpness = 1 // pixels for one pixel of the page, see resize()
  let effort = 1 // goes down on slow graphics chips
  renderer.toneMapping = ACESFilmicToneMapping
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = PCFShadowMap
  renderer.shadowMap.autoUpdate = false // only trains move, so the shadows are drawn again only while one is running

  const scene = new Scene()
  scene.environment = pictures.light
  scene.fog = new Fog('#fff', 90, 800)
  const camera = new PerspectiveCamera(34, 1, 1, 900)
  const material = makeMaterials(pictures)
  material.trainGlass = material.glass.clone()
  material.trainGlass.emissive.set('#ffd9a0')
  material.door = new MeshStandardMaterial({ color: '#c9ccd0', roughness: 0.35 })
  const glow = glowTexture()
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches

  const lamp = (color, size, parent = scene) => {
    const sprite = new Sprite(new SpriteMaterial({ map: glow, color, blending: AdditiveBlending, depthWrite: false, transparent: true, fog: false }))
    sprite.scale.setScalar(size)
    parent.add(sprite)
    return sprite
  }

  // ---- light. The sun stands where it stands in the photograph of the sky.
  const sun = new DirectionalLight()
  sun.position.set(82, 44, 46)
  sun.castShadow = true
  Object.assign(sun.shadow.camera, { left: -85, right: 85, top: 62, bottom: -62, near: 5, far: 260 })
  sun.shadow.mapSize.setScalar(2048)
  sun.shadow.normalBias = 0.05
  sun.shadow.bias = -0.0004
  scene.add(sun)
  const sky = makeSky(pictures.sky)
  scene.add(sky)

  // ---- land and tracks
  const ground = new Mesh(new PlaneGeometry(1200, 1200).rotateX(-Math.PI / 2), material.grass)
  const uv = ground.geometry.attributes.uv
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * 1200, uv.getY(i) * 1200)
  ground.receiveShadow = true
  scene.add(ground)
  const paths = ROWS.map(trackTo)
  const siding = new CurvePath()
  siding.add(new LineCurve3(new Vector3(-66, 0, 7), new Vector3(-40, 0, 7)))
  siding.add(new CubicBezierCurve3(new Vector3(-40, 0, 7), new Vector3(-30, 0, 7), new Vector3(-28, 0, 0), new Vector3(-18, 0, 0)))
  const backTrack = new LineCurve3(new Vector3(-250, 0, -24), new Vector3(250, 0, -24))
  const whole = (path) => ({ path, from: 0, to: path.getLength() })
  const beside = makeTracks(scene, material, [whole(paths[1]), ...[0, 2].map((i) => ({ ...whole(paths[i]), from: MAIN })), whole(siding), whole(backTrack)])

  // ---- buildings
  const terminals = ROWS.map((z, i) => {
    const parts = makeStation(scene, material, { x: 45, z, length: 18, name: names[i], tint: '#777' })
    return { ...parts, color: new Color(), power: 1, wanted: 1 }
  })
  const home = makeStation(scene, material, { x: -71, z: 0, length: 16, tint: '#5d656d' })
  const signals = ROWS.map((z) => ({
    state: '',
    lights: makeSignal(scene, material, 9.5, z - 3.6).map(({ bulb, color, x, y, z: across }) => {
      const halo = lamp(color, 2.6)
      halo.position.set(x, y, across)
      return { bulb, halo }
    }),
  }))
  const gateway = makeSignalBox(scene, material)
  gateway.group.position.set(-25, 0, -11)
  // By night the windows throw light on the ground. By day these lights are off and cost nothing.
  const nightLights = [[-25, 6.4, -6, 130], [36, 7, 0, 420], [-64, 5.4, 0, 110]].map(([x, y, z, power]) => {
    const light = new PointLight('#ffc27a', power, 34, 1.7)
    light.position.set(x, y, z)
    scene.add(light)
    return light
  })
  makePoles(scene, material, -18.6)

  // ---- plants, where nothing else stands
  const taken = [...beside.map((p) => [p.x, p.z, 0]), [-25, -11, 6.5], [-31, -9, 5], ...ROWS.flatMap((z) => [36, 45, 54].map((x) => [x, z, 7])), [-71, 0, 7], [-64, 0, 7], [-78, 0, 7]]
  const cells = new Map()
  for (const place of taken) {
    const key = `${Math.floor(place[0] / 10)},${Math.floor(place[1] / 10)}`
    cells.set(key, [...(cells.get(key) ?? []), place])
  }
  const free = (x, z, room) => {
    for (let i = -1; i <= 1; i++) {
      for (let j = -1; j <= 1; j++) {
        for (const [px, pz, size] of cells.get(`${Math.floor(x / 10) + i},${Math.floor(z / 10) + j}`) ?? []) {
          if ((px - x) ** 2 + (pz - z) ** 2 < (room + size) ** 2) return false
        }
      }
    }
    return true
  }
  makeForest(scene, pictures, free, small)
  makeTufts(scene, pictures, free, small ? 3500 : 9000)

  // ---- trains
  function buildTrain(color) {
    const band = new MeshStandardMaterial({ color, roughness: 0.3 })
    const lights = makeLamp()
    const cars = Array.from({ length: CARS }, (_, i) => {
      const car = makeCar(material, band, lights)
      if (i) car.turned = true
      scene.add(car)
      return car
    })
    const head = lamp('#fff1d6', 5, cars[0])
    head.position.set(CAR / 2 + 0.4, 1.3, 0)
    return { cars, band, head }
  }
  const point = new Vector3()
  const behind = new Vector3()
  function putTrain(train, path, s, hide) {
    const length = path.getLength()
    train.cars.forEach((car, i) => {
      const middle = s - CAR / 2 - i * (CAR + 0.5)
      path.getPointAt(MathUtils.clamp((middle + BOGIE) / length, 0, 1), point)
      path.getPointAt(MathUtils.clamp((middle - BOGIE) / length, 0, 1), behind)
      car.position.addVectors(point, behind).multiplyScalar(0.5)
      car.position.y = RAIL_TOP
      car.rotation.y = Math.atan2(behind.z - point.z, point.x - behind.x) + (car.turned ? Math.PI : 0)
      car.visible = !hide || (car.position.x > -71 && car.position.x < 46)
    })
  }
  const parked = buildTrain('#2b2b2b')
  putTrain(parked, siding, TRAIN + 3)
  parked.head.visible = false

  const spare = []
  const trains = []
  const queue = []
  const pulses = []
  let headlight = times.light.head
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
    const sprite = lamp('#ffe9c4', 5)
    pulses.push({ sprite, line, s: paths[line].getLength() - 14 })
  }

  // ---- look
  let time = times.light
  const inkColor = new Color('#17191c')
  const dead = new Color('#6b6b6b')

  function setTheme(theme) {
    time = times[theme]
    const css = getComputedStyle(document.documentElement)
    scene.fog.color.set(time.haze)
    sky.material.color.set(time.sky)
    sun.color.set(time.sun)
    sun.intensity = time.sunlight
    scene.environmentIntensity = time.air
    renderer.toneMappingExposure = time.exposure
    gateway.room.emissiveIntensity = time.room
    for (const light of nightLights) light.visible = theme === 'dark'
    material.trainGlass.emissiveIntensity = theme === 'dark' ? 0.55 : 0
    terminals.forEach((t, i) => t.color.set(css.getPropertyValue(`--line-${i + 1}`).trim()))
    headlight = time.head
    for (const t of [...trains, ...spare]) t.head.material.opacity = headlight
    for (const part of [home.lamps, home.inside]) part.emissiveIntensity = time.hall * 0.5
    dirty = true
  }

  function setLines(lines) {
    lines.forEach(({ breaker, working }, i) => {
      if (signals[i].state !== breaker) dirty = true
      signals[i].state = breaker
      terminals[i].wanted = working ? 1 : 0
    })
  }

  function paintLines(dt) {
    terminals.forEach((t, i) => {
      t.power = MathUtils.damp(t.power, t.wanted, 4, dt)
      t.roof.color.copy(dead).lerp(t.color, 0.35 + 0.4 * t.power)
      t.lamps.emissiveIntensity = t.power * (1.2 + time.hall)
      t.inside.emissiveIntensity = t.power * time.hall * 0.4
    })
    nightLights[1].intensity = 140 * terminals.reduce((sum, t) => sum + t.power, 0)
    signals.forEach(({ lights, state }) => {
      const lit = { open: 0, half_open: 1, closed: 2 }[state]
      lights.forEach(({ bulb, halo }, i) => {
        bulb.material.emissiveIntensity = i === lit ? 1.5 : 0.02
        halo.material.opacity = i === lit ? time.halo : 0
      })
    })
  }

  // ---- camera
  let chapter = 0
  let seen = 0
  let opening = still ? 1 : 0
  let flownSince = 0
  const from = new Vector3()
  const to = new Vector3()
  const other = new Vector3()
  function aim(dt) {
    const set = camera.aspect < 0.85 ? views.tall : views.wide
    seen = still ? chapter : MathUtils.damp(seen, chapter, 5, dt)
    const i = Math.min(set.length - 2, Math.floor(seen))
    const t = MathUtils.smoothstep(seen - i, 0, 1)
    from.fromArray(set[i][0]).lerp(other.fromArray(set[i + 1][0]), t)
    to.fromArray(set[i][1]).lerp(other.fromArray(set[i + 1][1]), t)
    if (camera.aspect >= 0.85 && camera.aspect < 1.75) from.sub(to).multiplyScalar(Math.min(1.7, 1.75 / camera.aspect)).add(to)
    if (!still) {
      opening = flownSince ? Math.min(1, Math.max(0, performance.now() - flownSince) / 2600) : 0 // by the clock, so it is over in time on a slow computer too
      const rise = (1 - opening) ** 3
      from.x -= 34 * rise
      from.y -= from.y * 0.72 * rise
      from.z -= 38 * rise * (camera.aspect < 0.85 ? 0 : 1)
    }
    camera.position.copy(from)
    camera.lookAt(to)
    sky.position.set(from.x, 0, from.z)
  }

  // Where to put the labels, in CSS pixels.
  const anchor = new Vector3()
  const size = { w: 0, h: 0 }
  function project(x, y, z) {
    anchor.set(x, y, z).project(camera)
    return { x: ((anchor.x + 1) / 2) * size.w, y: ((1 - anchor.y) / 2) * size.h, visible: anchor.z < 1 }
  }

  let frame = 0
  let last = 0
  let dirty = true
  let sinceDeparture = 9
  function advance(dt) {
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
      p.sprite.position.set(point.x, 0.9, point.z)
    }
    paintLines(dt)
    aim(dt)
  }
  // A slow graphics chip gets fewer pixels, so that the trains keep running smoothly.
  let [slow, crawling, counted] = [0, 0, 0]
  function ease(took) {
    counted += 1
    if (took > 26) slow += 1
    if (took > 45) crawling += 1
    if (counted < 24) return
    if (slow > 12 && effort > 0.6) {
      effort = Math.max(0.6, effort - 0.2)
      resize()
    } else if (crawling > 12) onSlow?.()
    slow = crawling = counted = 0
  }

  // The part of the picture that the trains and lights cover, in CSS pixels: [left, top, right, bottom].
  function covered() {
    const area = [Infinity, Infinity, -Infinity, -Infinity]
    const include = ({ x, z }, [left, right], high, [back, front]) => {
      for (const dx of [left, right]) for (const y of [0, high]) for (const dz of [back, front]) {
        const at = project(x + dx, y, z + dz)
        area[0] = Math.min(area[0], at.x)
        area[1] = Math.min(area[1], at.y)
        area[2] = Math.max(area[2], at.x)
        area[3] = Math.max(area[3], at.y)
      }
    }
    // a car, with its shadow, which falls to the left and to the back
    for (const train of trains) for (const car of train.cars) if (car.visible) include(car.position, [-CAR / 2 - 11, CAR / 2 + 5], 7, [-8, 4])
    for (const { sprite } of pulses) include(sprite.position, [-3, 3], 4, [-3, 3])
    return area
  }

  function union(a, b) {
    return [Math.max(0, Math.min(a[0], b[0]) - 12), Math.max(0, Math.min(a[1], b[1]) - 12), Math.min(size.w, Math.max(a[2], b[2]) + 12), Math.min(size.h, Math.max(a[3], b[3]) + 12)]
  }

  // Three speeds: nothing moves, so nothing is drawn. Trains move, so only the picture around them is drawn again.
  // The camera moves or a light changes, so everything is drawn.
  let turn = 0
  let before = null // the area that the trains covered in the last picture
  let drew = false
  function draw(now) {
    frame = requestAnimationFrame(draw)
    const dt = Math.min(0.05, (now - last) / 1000)
    if (drew && !document.hidden) ease(now - last)
    last = now
    chapter = place()
    const whole = dirty || seen !== chapter || (!still && opening < 1) || terminals.some((t) => Math.abs(t.power - t.wanted) > 0.01)
    flownSince ||= now
    drew = whole || trains.length + queue.length + pulses.length > 0
    if (!drew) return
    if (dirty || (trains.length && ++turn % 3 === 0)) renderer.shadowMap.needsUpdate = true
    dirty = false
    if (!still && Math.abs(seen - chapter) < 0.0005) seen = chapter
    advance(still ? 10 : dt)
    const around = covered()
    if (!whole && before) {
      const [left, top, right, bottom] = union(before, around)
      before = around
      if (right <= left || bottom <= top) return
      renderer.setScissorTest(true)
      renderer.setScissor(left, size.h - bottom, right - left, bottom - top)
      renderer.render(scene, camera)
      renderer.setScissorTest(false)
      return
    }
    before = around
    renderer.render(scene, camera)
    onFrame?.(project)
  }

  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas
    if (!w || !h) return
    Object.assign(size, { w, h })
    sharpness = Math.min(window.devicePixelRatio, 1.5, Math.sqrt(MOST_PIXELS / (w * h))) * effort
    renderer.setPixelRatio(sharpness)
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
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
    start() { if (!frame) { last = performance.now(); frame = requestAnimationFrame(draw) } },
    stop() { cancelAnimationFrame(frame); frame = 0 },
    // Moves the scene by hand, for screenshots.
    step(seconds) { for (let t = 0; t < seconds; t += 0.04) advance(0.04)
      renderer.render(scene, camera); onFrame?.(project) },
    dispose() {
      cancelAnimationFrame(frame)
      renderer.dispose()
      Object.values(pictures).forEach((picture) => picture.dispose())
      forgetCar()
      scene.traverse((o) => { o.geometry?.dispose(); [o.material].flat().forEach((m) => m?.dispose()) })
    },
  }
}
