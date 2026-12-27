// Photographed materials for the yard. Where each picture comes from is in yard/README.md.
import { CanvasTexture, EquirectangularReflectionMapping, MeshBasicMaterial, MeshStandardMaterial, NoColorSpace, RepeatWrapping, SRGBColorSpace, TextureLoader, Vector2 } from 'three'
import { HDRLoader } from 'three/addons/loaders/HDRLoader.js'

const files = import.meta.glob('./yard/*.{webp,hdr}', { eager: true, query: '?url', import: 'default' })
const url = (name) => files[`./yard/${name}`]

export async function loadPictures(anisotropy) {
  const loader = new TextureLoader()
  const names = ['grass', 'gravel', 'brick', 'concrete', 'slate', 'wood', 'fir', 'tuft', 'sky', 'grass_n', 'gravel_n', 'brick_n', 'slate_n', 'wood_n', 'steel_n', 'fir_n', 'tuft_n']
  const loaded = await Promise.all(names.map(async (name) => {
    const texture = await loader.loadAsync(url(`${name}.webp`))
    texture.colorSpace = name.endsWith('_n') ? NoColorSpace : SRGBColorSpace
    texture.wrapS = texture.wrapT = RepeatWrapping
    texture.anisotropy = anisotropy
    return [name, texture]
  }))
  const light = await new HDRLoader().loadAsync(url('light.hdr'))
  light.mapping = EquirectangularReflectionMapping
  return { ...Object.fromEntries(loaded), light }
}

// All geometry has its texture coordinates in metres, so `size` is the width of the picture in the real world.
function surface(map, normalMap, size, more) {
  const sized = (texture) => {
    if (!texture) return null
    const copy = texture.clone()
    copy.repeat.setScalar(1 / size)
    return copy
  }
  return new MeshStandardMaterial({ map: sized(map), normalMap: sized(normalMap), roughness: 0.95, ...more })
}

// A dark patch with soft edges, for the ground under heavy things.
function softBox() {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 128
  const c = canvas.getContext('2d')
  c.filter = 'blur(9px)'
  c.fillRect(24, 24, 80, 80)
  return new CanvasTexture(canvas)
}

export function makeMaterials(t) {
  const plain = (color, roughness, metalness = 0) => new MeshStandardMaterial({ color, roughness, metalness })
  const grass = surface(t.grass, t.grass_n, 7, { color: '#a9c489', roughness: 1 })
  // A lawn that repeats every few metres looks like a carpet. Three sizes of the same picture hide that.
  grass.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace('#include <map_fragment>', `
      vec2 turned = mat2(0.8, -0.6, 0.6, 0.8) * vMapUv;
      vec3 near = texture2D(map, vMapUv).rgb, middle = texture2D(map, turned * 0.31).rgb;
      float far = texture2D(map, turned * 0.027 + 0.3).g, wide = texture2D(map, vMapUv * 0.0071).g;
      vec3 lawn = mix(near, middle, 0.45) * (0.45 + 1.5 * far + 1.6 * wide);
      diffuseColor.rgb *= mix(lawn, lawn * vec3(1.28, 1.08, 0.72), smoothstep(0.2, 0.42, far));`)
  }
  return {
    grass,
    ballast: surface(t.gravel, t.gravel_n, 3.4, { color: '#c9c2b8', normalScale: new Vector2(1.5, 1.5) }),
    sleeper: surface(t.wood, t.wood_n, 1.7, { color: '#a89d92' }),
    pole: surface(t.wood, t.wood_n, 1.2, { color: '#8d8072' }),
    brick: surface(t.brick, t.brick_n, 2.3, { color: '#d8c8bf' }),
    concrete: surface(t.concrete, null, 4, { color: '#b9b5ad' }),
    slate: surface(t.slate, t.slate_n, 3.2, { color: '#b8bcc6', roughness: 0.7 }),
    rust: plain('#5a4336', 0.85, 0.35),
    railTop: plain('#d5d8dc', 0.22, 1),
    steel: plain('#2a2d31', 0.5, 0.6),
    frame: plain('#e9e6de', 0.55),
    rubber: plain('#101113', 0.9),
    yellow: plain('#d9a514', 0.7),
    glass: new MeshStandardMaterial({ color: '#10151a', roughness: 0.06, metalness: 0.25, envMapIntensity: 1.5 }),
    shade: new MeshBasicMaterial({ map: softBox(), color: '#000000', transparent: true, opacity: 0.8, depthWrite: false }),
    paint: plain('#b4babf', 0.22),
    roofGrey: plain('#7d8288', 0.6, 0.2),
    roofSteel: (color) => surface(null, t.steel_n, 4, { color, roughness: 0.5, metalness: 0.35, normalScale: new Vector2(0.6, 0.6) }),
  }
}
