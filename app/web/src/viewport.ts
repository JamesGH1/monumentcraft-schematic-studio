/** The picture: renderer, scene, camera, and the loop that draws a frame only when something changed. */

import {
  Color,
  ColorManagement,
  DataArrayTexture,
  DoubleSide,
  GLSL3,
  Group,
  LinearFilter,
  LinearMipmapLinearFilter,
  LinearSRGBColorSpace,
  Mesh,
  OrthographicCamera,
  PerspectiveCamera,
  PlaneGeometry,
  RawShaderMaterial,
  RepeatWrapping,
  RGBAFormat,
  Scene,
  Vector2,
  Vector3,
  Vector4,
  WebGLRenderer,
  FrontSide,
} from 'three'
import { CameraRig, crossing, FIELD_OF_VIEW, type Ray } from './camera.ts'
import { type Hit, pick, type PickRange } from './pick.ts'
import type { Palette } from './palette.ts'
import { MeshPool } from './pool.ts'
import { type Look, type Passes, UNCUT } from './regions.ts'
import { BLOCK_FRAGMENT, BLOCK_VERTEX, GRID_FRAGMENT, GRID_VERTEX } from './shaders.ts'
import type { Box, Sections, Vec3 } from './world.ts'

export const BACKGROUND = 0x4a4e54

ColorManagement.enabled = false

/** Does its part of a frame and says whether it needs another one. */
export type FrameStep = (seconds: number) => boolean

/**
 * Mix the blocks' own colours towards this one, 0 to 1. With `grey` they lose their colour first, and only their
 * light and dark shows through: then the tint looks the same on every block.
 */
export interface Wash {
  colour: number
  amount: number
  grey?: boolean
  striped?: boolean
}

const UNWASHED: Wash = { colour: 0, amount: 0 }

export function setWash({ wash, manner }: Pick<Look, 'wash' | 'manner'>, to: Wash = UNWASHED): void {
  const { r, g, b } = new Color(to.colour)
  wash.set(r, g, b, to.amount)
  manner.set(to.grey ? 1 : 0, to.striped ? 1 : 0)
}

export interface LookOptions {
  wash?: Wash
  /** Below 1 the blocks are see-through. */
  opacity?: number
  /** Draw over the same blocks in another layer. */
  inFront?: boolean
  /** Draw it also where other blocks hide it. */
  through?: boolean
}

/** Words of mesh data sent to the graphics card per frame while a design fills in: 4 MB. */
const UPLOAD_BUDGET = 1 << 20

export class Viewport {
  readonly rig = new CameraRig()
  readonly pool = new MeshPool()
  readonly scene = new Scene()
  readonly steps: FrameStep[] = []
  readonly renderer: WebGLRenderer
  /** The box of the whole design: sets the grid, the far plane and where picking starts. */
  bounds: Box | null = null
  /** Which layers are shown, by world height. */
  range: PickRange = UNCUT
  onDrawn: (now: number) => void = () => {}
  /** The graphics card gave up on us. When it is back, the page loads again. */
  onLost: () => void = () => {}
  /** Script time the latest frame took. */
  lastFrameMs = 0

  readonly #canvas: HTMLCanvasElement
  readonly #perspective = new PerspectiveCamera((FIELD_OF_VIEW * 180) / Math.PI)
  readonly #parallel = new OrthographicCamera()
  readonly #textures: { value: DataArrayTexture | null } = { value: null }
  readonly #grow = { value: new Vector2() }
  readonly #cut = { value: new Vector2() }
  readonly #grid = makeGrid()
  #scheduled = false
  #last = 0

  constructor(canvas: HTMLCanvasElement) {
    this.#canvas = canvas
    this.renderer = new WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' })
    this.renderer.outputColorSpace = LinearSRGBColorSpace
    this.renderer.setClearColor(BACKGROUND)
    this.renderer.info.autoReset = false
    this.scene.add(this.#grid)
    // Everything on the graphics card is lost then, and what we sent it is not kept here.
    canvas.addEventListener('webglcontextlost', (event) => {
      event.preventDefault()
      this.onLost()
    })
    canvas.addEventListener('webglcontextrestored', () => location.reload())
    this.pool.onReady = () => this.invalidate()
    new ResizeObserver(() => this.invalidate()).observe(canvas.parentElement!)
  }

  /** Ask for a frame. Cheap to call often. */
  invalidate(): void {
    if (this.#scheduled) return
    this.#scheduled = true
    requestAnimationFrame((now) => {
      this.#scheduled = false
      this.drawNow(now)
    })
  }

  /** One frame, `now` being the browser's time of it. */
  drawNow(now: number): void {
    const start = performance.now()
    const pause = (now - this.#last) / 1000
    this.#last = now
    let more = false
    for (const step of this.steps) more = step(Math.min(pause, 0.05)) || more
    this.pool.deliver(UPLOAD_BUDGET)
    this.draw()
    this.lastFrameMs = performance.now() - start
    this.onDrawn(now)
    if (more || this.pool.hasResults) this.invalidate()
  }

  draw(): void {
    this.measure()
    const camera = this.#syncCamera()
    this.renderer.info.reset()
    this.renderer.render(this.scene, camera)
  }

  /** Take over the size of the space the page gives us. */
  measure(): void {
    const { clientWidth, clientHeight } = this.#canvas.parentElement!
    const ratio = Math.min(devicePixelRatio, 2)
    if (this.rig.width === clientWidth && this.rig.height === clientHeight && this.renderer.getPixelRatio() === ratio) {
      return
    }
    this.rig.width = Math.max(clientWidth, 1)
    this.rig.height = Math.max(clientHeight, 1)
    this.renderer.setPixelRatio(ratio)
    this.renderer.setSize(this.rig.width, this.rig.height)
  }

  #syncCamera(): PerspectiveCamera | OrthographicCamera {
    const { rig } = this
    const { right, up, forward } = rig.basis
    const { nearest, farthest } = this.#distances()
    const camera = rig.parallel ? this.#parallel : this.#perspective
    camera.matrixAutoUpdate = false
    camera.matrix.makeBasis(new Vector3(...right), new Vector3(...up), new Vector3(...forward).negate())
    camera.matrix.setPosition(...rig.position)
    camera.updateMatrixWorld(true)
    const aspect = rig.width / rig.height
    // About a third of a pixel, whatever the distance.
    if (rig.parallel) {
      const half = rig.halfHeight
      Object.assign(this.#parallel, { left: -half * aspect, right: half * aspect, top: half, bottom: -half })
      this.#parallel.near = -farthest
      this.#grow.value.set((0.7 * half) / rig.height, 0)
    } else {
      this.#perspective.aspect = aspect
      this.#perspective.near = Math.max(0.1, nearest * 0.5)
      this.#grow.value.set(0, (0.7 * Math.tan(FIELD_OF_VIEW / 2)) / rig.height)
    }
    camera.far = farthest
    camera.updateProjectionMatrix()
    this.#placeGrid(farthest)
    return camera
  }

  /** How far from the camera the design begins and ends, with room for the grid. */
  #distances(): { nearest: number; farthest: number } {
    const [x, y, z] = this.rig.position
    const box = this.bounds ?? [0, 0, 0, 15, 15, 15]
    const outside = (n: number, low: number, high: number) => Math.max(low - n, 0, n - high)
    const across = (n: number, low: number, high: number) => Math.max(Math.abs(n - low), Math.abs(n - high))
    const reach = (f: typeof outside) =>
      Math.hypot(f(x, box[0] - 2, box[3] + 3), f(y, box[1] - 2, box[4] + 3), f(z, box[2] - 2, box[5] + 3))
    return { nearest: reach(outside), farthest: reach(across) + 600 }
  }

  #placeGrid(farthest: number): void {
    const box = this.bounds ?? [0, 0, 0, 15, 15, 15]
    const uniforms = (this.#grid.material as RawShaderMaterial).uniforms
    const span = Math.max(box[3] - box[0], box[5] - box[2])
    const radius = Math.min(span * 0.5 + 250, farthest)
    this.#grid.position.set((box[0] + box[3]) / 2, box[1] - 0.02, (box[2] + box[5]) / 2)
    this.#grid.scale.set(radius * 2, 1, radius * 2)
    uniforms['centre'].value.copy(this.#grid.position)
    uniforms['radius'].value = radius
  }

  setTextures(pixels: Uint8Array<ArrayBuffer>): void {
    fillTransparent(pixels)
    const texture = new DataArrayTexture(pixels, 16, 16, pixels.length / 1024)
    texture.format = RGBAFormat
    texture.wrapS = texture.wrapT = RepeatWrapping
    texture.magFilter = LinearFilter
    texture.minFilter = LinearMipmapLinearFilter
    texture.generateMipmaps = true
    texture.anisotropy = Math.min(8, this.renderer.capabilities.getMaxAnisotropy())
    texture.needsUpdate = true
    this.#textures.value = texture
  }

  /** The height range the `cut` materials draw. */
  setCut(range: PickRange): void {
    this.range = range
    this.#cut.value.set(Math.max(range.bottom, -1e6), Math.min(range.top + 1, 1e6))
  }

  makeLook({ wash, opacity = 1, inFront = false, through = false }: LookOptions = {}): Look {
    const tint = { wash: new Vector4(), manner: new Vector2() }
    setWash(tint, wash)
    const uniforms = {
      textures: this.#textures,
      grow: this.#grow,
      cut: this.#cut,
      wash: { value: tint.wash },
      manner: { value: tint.manner },
      opacity: { value: opacity },
    }
    const make = (defines: Record<string, string>, nearer: boolean, pass: 'CUTOUT' | 'TRANSLUCENT' | null) =>
      new RawShaderMaterial({
        glslVersion: GLSL3,
        vertexShader: BLOCK_VERTEX,
        fragmentShader: BLOCK_FRAGMENT,
        uniforms,
        defines: pass ? { ...defines, [pass]: '' } : defines,
        transparent: pass === 'TRANSLUCENT' || opacity < 1,
        depthWrite: pass !== 'TRANSLUCENT' && opacity === 1,
        depthTest: !through,
        side: pass === 'CUTOUT' ? DoubleSide : FrontSide,
        polygonOffset: nearer || inFront,
        polygonOffsetFactor: -1,
        polygonOffsetUnits: inFront ? -4 : -1,
      })
    const passes = (defines: Record<string, string>, nearer = false): Passes => [
      make(defines, nearer, null),
      make(defines, nearer, 'CUTOUT'),
      make(defines, nearer, 'TRANSLUCENT'),
    ]
    return { whole: passes({}), cut: passes({ CUT: '' }), caps: passes({ CAPS: '' }, true), ...tint }
  }

  /** Compile ahead of time what a first cut would otherwise stop to compile. */
  warm(look: Look): void {
    const group = new Group()
    for (const passes of [look.whole, look.cut, look.caps]) {
      for (const material of passes) group.add(new Mesh(new PlaneGeometry(), material))
    }
    void this.renderer.compileAsync(group, this.#perspective)
  }

  pointAt(event: { clientX: number; clientY: number }): [number, number] {
    const frame = this.#canvas.getBoundingClientRect()
    return [event.clientX - frame.left, event.clientY - frame.top]
  }

  /** The ray under a point of the picture, started where it enters the design (or null if it misses it). */
  rayInto(x: number, y: number): { ray: Ray; limit: number } | null {
    const { origin, direction } = this.rig.ray(x, y)
    const box = this.bounds
    if (box === null) return null
    const low: Vec3 = [box[0], Math.max(box[1], this.range.bottom), box[2]]
    const high: Vec3 = [box[3] + 1, Math.min(box[4], this.range.top) + 1, box[5] + 1]
    const inside = crossing({ origin, direction }, low, high, this.rig.parallel ? -Infinity : 0)
    if (inside === null) return null
    let [enter, leave] = inside
    // Start a hair outside, so the first cell is entered through its face.
    if (enter !== 0) enter -= 1e-3
    const start = origin.map((o, i) => o + direction[i] * enter) as Ray['origin']
    return { ray: { origin: start, direction }, limit: leave - enter + 1 }
  }

  pick(x: number, y: number, sections: Sections, palette: Palette): Hit | null {
    const aim = this.rayInto(x, y)
    return aim && pick(aim.ray, sections, palette, aim.limit, this.range)
  }
}

/** Gives see-through texels the average colour of the others, so that shrunken textures get no dark rims. */
function fillTransparent(pixels: Uint8Array): void {
  for (let start = 0; start < pixels.length; start += 1024) {
    const sum = [0, 0, 0]
    let seen = 0
    for (let i = start; i < start + 1024; i += 4) {
      if (pixels[i + 3] < 8) continue
      for (let c = 0; c < 3; c++) sum[c] += pixels[i + c]
      seen++
    }
    if (seen === 0 || seen === 256) continue
    for (let i = start; i < start + 1024; i += 4) {
      if (pixels[i + 3] < 8) for (let c = 0; c < 3; c++) pixels[i + c] = sum[c] / seen
    }
  }
}

function makeGrid(): Mesh {
  const geometry = new PlaneGeometry(1, 1).rotateX(-Math.PI / 2)
  const material = new RawShaderMaterial({
    glslVersion: GLSL3,
    vertexShader: GRID_VERTEX,
    fragmentShader: GRID_FRAGMENT,
    uniforms: { centre: { value: new Vector3() }, radius: { value: 1 }, ink: { value: new Color(0xb4bac4) } },
    transparent: true,
    depthWrite: false,
    side: DoubleSide,
  })
  const grid = new Mesh(geometry, material)
  grid.frustumCulled = false
  grid.renderOrder = -1
  return grid
}

