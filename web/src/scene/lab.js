// What stands behind the sign-in page: an agent, its tools and three language models as chips on a white
// table. Tokens travel between them through clear tubes that pass below the form, as they do in the gateway.
import {
  ACESFilmicToneMapping, CanvasTexture, CatmullRomCurve3, Color, DirectionalLight, Fog, Group, InstancedMesh, Mesh, MeshBasicMaterial, MeshPhysicalMaterial,
  MeshStandardMaterial, Object3D, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Scene, SphereGeometry, SRGBColorSpace, TubeGeometry, Vector3, VSMShadowMap, WebGLRenderer,
} from 'three'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'

const GRID = 7 // small lamps on each side of a model chip
const looks = {
  light: { table: '#f3f3f2', plate: '#ffffff', chip: '#17181a', print: '#f4f4f4', tube: '#c9ccd0', token: '#101010', lampOff: '#2b2d30', lampOn: '#ffffff', sun: 2.6, room: 0.55 },
  dark: { table: '#101010', plate: '#1d1e20', chip: '#050505', print: '#ededed', tube: '#6f747a', token: '#ffffff', lampOff: '#1b1c1e', lampOn: '#ffffff', sun: 1.5, room: 0.28 },
}

// name, size, place on a wide screen, place on a phone (x, z)
const chips = {
  agent: ['AI Agent', 2.5, [-6.1, -0.3], [-1.1, -7.2]],
  tools: ['Tools', 1.35, [-8.3, -3.5], [-3.4, -9.4]],
  memory: ['Memory', 1.35, [-7.1, 3.3], [2.6, -8.6]],
  one: ['LLM', 2.05, [6.0, -3.7], [-3.0, 6.6]],
  two: ['LLM', 2.05, [7.7, 0.1], [0.05, 7.6]],
  three: ['LLM', 2.05, [5.7, 3.5], [3.05, 6.6]],
}
const ways = [['agent', 'one'], ['agent', 'two'], ['agent', 'three'], ['tools', 'agent'], ['memory', 'agent']]

function label(text, small) {
  const canvas = document.createElement('canvas')
  canvas.width = 512
  canvas.height = 160
  const pen = canvas.getContext('2d')
  pen.fillStyle = '#fff'
  pen.font = `600 ${small ? 104 : 92}px 'Inter Variable', system-ui, sans-serif`
  pen.textAlign = 'center'
  pen.textBaseline = 'middle'
  pen.fillText(text, 256, 84)
  const texture = new CanvasTexture(canvas)
  texture.colorSpace = SRGBColorSpace
  texture.anisotropy = 8
  return texture
}

export function createLab(canvas) {
  const renderer = new WebGLRenderer({ canvas, antialias: true, powerPreference: 'low-power' })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.6, Math.sqrt(1.7e6 / (window.innerWidth * window.innerHeight))))
  renderer.toneMapping = ACESFilmicToneMapping
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = VSMShadowMap
  renderer.shadowMap.autoUpdate = false // only the tokens move, and they are too small to matter

  const scene = new Scene()
  const camera = new PerspectiveCamera(30, 1, 1, 80)
  const maker = new PMREMGenerator(renderer)
  const room = maker.fromScene(new RoomEnvironment(), 0.04)
  scene.environment = room.texture
  maker.dispose()

  const paint = {
    table: new MeshStandardMaterial({ roughness: 0.95 }),
    plate: new MeshPhysicalMaterial({ roughness: 0.5, clearcoat: 0.35, clearcoatRoughness: 0.4 }),
    chip: new MeshPhysicalMaterial({ roughness: 0.52, metalness: 0.2, clearcoat: 0.3, clearcoatRoughness: 0.45, envMapIntensity: 0.6 }),
    tube: new MeshPhysicalMaterial({ roughness: 0.08, transparent: true, opacity: 0.34, clearcoat: 1, depthWrite: false }),
    pin: new MeshStandardMaterial({ color: '#b9bcc0', roughness: 0.3, metalness: 1 }),
    token: new MeshStandardMaterial({ roughness: 0.25 }),
  }
  const prints = []
  const add = (geometry, material, x, y, z, parent = scene, shadow = true) => {
    const mesh = new Mesh(geometry, material)
    mesh.position.set(x, y, z)
    mesh.castShadow = shadow
    mesh.receiveShadow = true
    parent.add(mesh)
    return mesh
  }

  const sun = new DirectionalLight('#ffffff')
  sun.position.set(-7, 13, -6)
  sun.castShadow = true
  Object.assign(sun.shadow.camera, { left: -14, right: 14, top: 14, bottom: -14, near: 1, far: 40 })
  sun.shadow.mapSize.set(2048, 2048)
  sun.shadow.radius = 7
  sun.shadow.blurSamples = 16
  sun.shadow.bias = -0.0004
  scene.add(sun)
  const table = add(new PlaneGeometry(120, 120), paint.table, 0, 0, 0, scene, false)
  table.rotation.x = -Math.PI / 2

  // ---- chips
  const place = new Object3D()
  const colour = new Color()
  const parts = Object.fromEntries(Object.entries(chips).map(([id, [text, size]]) => {
    const group = new Group()
    const model = text === 'LLM'
    add(new RoundedBoxGeometry(size * 1.32, 0.2, size * 1.32, 4, 0.09), paint.plate, 0, 0.1, 0, group)
    add(new RoundedBoxGeometry(size, 0.34, size, 5, 0.1), paint.chip, 0, 0.36, 0, group)
    const pins = new InstancedMesh(new RoundedBoxGeometry(0.09, 0.05, 0.2, 2, 0.02), paint.pin, 36)
    for (let i = 0; i < 36; i++) {
      const side = i % 4
      const along = (Math.floor(i / 4) - 4) * (size / 10)
      const out = size / 2 + 0.07
      place.position.set([along, out, along, -out][side], 0.225, [out, along, -out, along][side])
      place.rotation.set(0, side % 2 ? Math.PI / 2 : 0, 0)
      place.updateMatrix()
      pins.setMatrixAt(i, place.matrix)
    }
    group.add(pins)
    const print = new MeshBasicMaterial({ map: label(text, size < 1.5), transparent: true, depthWrite: false })
    prints.push(print)
    const width = size * (model ? 0.62 : 0.84)
    const name = new Mesh(new PlaneGeometry(width, width * 0.3125), print)
    name.rotation.x = -Math.PI / 2
    name.position.set(0, 0.534, model ? size * 0.31 : 0)
    group.add(name)
    let lamps = null
    if (model) {
      lamps = new InstancedMesh(new SphereGeometry(0.032, 10, 8), new MeshBasicMaterial(), GRID * GRID)
      for (let i = 0; i < GRID * GRID; i++) {
        place.position.set(((i % GRID) - (GRID - 1) / 2) * 0.17, 0.535, (Math.floor(i / GRID) - (GRID - 1) / 2) * 0.15 - size * 0.12)
        place.rotation.set(0, 0, 0)
        place.updateMatrix()
        lamps.setMatrixAt(i, place.matrix)
        lamps.setColorAt(i, colour.set('#000'))
      }
      group.add(lamps)
    }
    scene.add(group)
    return [id, { group, size, lamps, busy: 0, phases: Array.from({ length: GRID * GRID }, (_, i) => (i * 7.31) % 6.28) }]
  }))

  // ---- tubes and tokens
  let tubes = []
  const COUNT = 140
  const tokens = new InstancedMesh(new SphereGeometry(0.074, 16, 12), paint.token, COUNT)
  tokens.frustumCulled = false
  scene.add(tokens)
  const queue = Array.from({ length: COUNT }, () => null)

  function layout(tall) {
    for (const [id, [, , wide, phone]] of Object.entries(chips)) parts[id].group.position.set((tall ? phone : wide)[0], 0, (tall ? phone : wide)[1])
    for (const t of tubes) { scene.remove(t.mesh); t.mesh.geometry.dispose() }
    tubes = ways.map(([a, b], i) => {
      const [from, to] = [parts[a], parts[b]]
      const start = from.group.position.clone()
      const end = to.group.position.clone()
      const middle = start.clone().lerp(end, 0.5)
      const lane = i < 3 ? (i - 1) * 0.55 : 0
      const flat = tall
        ? [new Vector3(start.x + lane, 0.2, start.z + from.size * 0.72), new Vector3(lane, 0.2, middle.z - 1.2), new Vector3(lane + (end.x - lane) * 0.25, 0.2, middle.z + 1.6), new Vector3(end.x, 0.2, end.z - to.size * 0.72)]
        : [new Vector3(start.x + from.size * 0.72, 0.2, start.z + lane), new Vector3(middle.x - 1.6, 0.2, i < 3 ? lane : middle.z), new Vector3(middle.x + 1.4, 0.2, i < 3 ? lane + (end.z - lane) * 0.3 : middle.z), new Vector3(end.x - to.size * 0.72, 0.2, end.z)]
      if (i > 2) { // short ones, from the tools and the memory to the agent
        const side = Math.sign(end.z - start.z)
        flat.splice(0, 4, new Vector3(start.x + from.size * 0.72, 0.2, start.z), new Vector3(Math.max(start.x + from.size * 1.05, start.x + (end.x - start.x) * 0.75), 0.2, start.z + (end.z - start.z) * 0.16), new Vector3(Math.max(end.x - to.size * 0.18, start.x + from.size * 0.98), 0.2, end.z - side * to.size * 0.74))
      }
      const curve = new CatmullRomCurve3(flat, false, 'centripetal')
      const mesh = new Mesh(new TubeGeometry(curve, 90, 0.105, 14), paint.tube)
      mesh.castShadow = true
      scene.add(mesh)
      return { curve, mesh, from, to, length: curve.getLength() }
    })
    renderer.shadowMap.needsUpdate = true
  }

  // A request goes out as a short burst, and a longer answer comes back.
  let next = 0
  let turn = 0
  function send(time) {
    if (time < next) return
    const tube = turn % 4 === 3 ? 3 + (turn >> 2) % 2 : turn % 3
    turn += 1
    next = time + 0.7 + ((turn * 0.618) % 1) * 0.8
    const free = queue.flatMap((t, i) => (t ? [] : [i]))
    const answer = tube > 2 ? 0 : 11
    for (let i = 0; i < 6 + answer && i < free.length; i++) {
      const back = i >= 6
      queue[free[i]] = { tube, back, at: time + (back ? tubes[tube].length / 3.4 + 0.9 + (i - 6) * 0.13 : i * 0.11) }
    }
  }

  const spot = new Vector3()
  let look = looks.light
  function move(time, dt) {
    send(time)
    queue.forEach((token, i) => {
      let shown = false
      if (token) {
        const { curve, length, from, to } = tubes[token.tube]
        const part = ((time - token.at) * 3.4) / length
        if (part >= 1) {
          (token.back ? from : to).busy = 1
          queue[i] = null
        } else if (part > 0) {
          curve.getPointAt(token.back ? 1 - part : part, spot)
          shown = true
          if (token.back) to.busy = Math.max(to.busy, 0.7)
        }
      }
      place.position.copy(shown ? spot : spot.set(0, -5, 0))
      place.rotation.set(0, 0, 0)
      place.updateMatrix()
      tokens.setMatrixAt(i, place.matrix)
    })
    tokens.instanceMatrix.needsUpdate = true
    for (const part of Object.values(parts)) {
      if (!part.lamps) continue
      part.busy = Math.max(0, part.busy - dt * 0.55)
      part.phases.forEach((phase, i) => {
        const wave = 0.5 + 0.5 * Math.sin(time * (3.1 + (i % 5) * 0.7) + phase * 3)
        part.lamps.setColorAt(i, colour.set(look.lampOff).lerp(on, Math.min(1, 0.08 + part.busy * wave ** 2 * 1.3)))
      })
      part.lamps.instanceColor.needsUpdate = true
    }
  }
  const on = new Color()

  function setTheme(theme) {
    look = looks[theme]
    for (const name of ['table', 'plate', 'chip', 'tube', 'token']) paint[name].color.set(look[name])
    for (const print of prints) print.color.set(look.print)
    on.set(look.lampOn)
    sun.intensity = look.sun
    scene.environmentIntensity = look.room
    scene.background = new Color(look.table)
    scene.fog = new Fog(look.table, 24, 44)
  }

  let tall = null
  let frame = 0
  let last = 0
  let clock = 0
  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas
    if (!w || !h) return
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    if (tall !== w / h < 0.9) layout(tall = w / h < 0.9)
    if (!frame) { // a still picture has to be drawn again
      aim(clock)
      renderer.render(scene, camera)
    }
  }

  function aim(time) {
    const far = tall ? 1.42 : Math.max(1, 1.62 / camera.aspect)
    const x = Math.sin(time * 0.13) * 0.7
    camera.position.set(x, 17 * far, 12.5 * far + Math.sin(time * 0.09) * 0.4)
    camera.lookAt(x * 0.25, 0, tall ? 0.2 : 0.3)
  }

  function draw(now) {
    frame = requestAnimationFrame(draw)
    const dt = Math.min(0.05, (now - last) / 1000)
    last = now
    clock += dt
    move(clock, dt)
    aim(clock)
    renderer.render(scene, camera)
    // A computer without a graphics card gets a coarser picture, and then a still one, so that typing stays quick.
    slow = dt > 0.045 ? slow + 1 : Math.max(0, slow - 1)
    if (slow > 12) {
      slow = 0
      if (coarse) return stop()
      coarse = true
      renderer.setPixelRatio(0.6)
      resize()
    }
  }
  let slow = 0
  let coarse = false
  function stop() { cancelAnimationFrame(frame); frame = 0 }

  return {
    setTheme, resize,
    start() { if (!frame) { last = performance.now(); frame = requestAnimationFrame(draw) } },
    stop,
    step(seconds) { for (let t = 0; t < seconds; t += 0.05) { clock += 0.05; move(clock, 0.05) } aim(clock); renderer.render(scene, camera) },
    dispose() {
      cancelAnimationFrame(frame)
      room.dispose()
      scene.traverse((o) => { o.geometry?.dispose(); [o.material].flat().forEach((m) => { m?.map?.dispose(); m?.dispose() }) })
      renderer.dispose()
    },
  }
}
