/**
 * What is on the screen: the design, or the design with a suggestion in it, cut open or whole, and from where.
 * Everything that looks at blocks (pointer, camera, counts, empty notes) asks here, so that all of them mean
 * the blocks one sees.
 */

import type { Pose } from './camera.ts'
import { Controls, type Terrain, type ToolHands } from './controls.ts'
import type { Doc } from './doc.ts'
import { Marks } from './marks.ts'
import type { Hit, PickRange } from './pick.ts'
import { type Look, RegionLayer, UNCUT } from './regions.ts'
import { Review, type ReviewView } from './review.ts'
import { Signal } from './signal.ts'
import { Viewport } from './viewport.ts'
import { around, type Box, type Sections, type Vec3 } from './world.ts'

/** What of a proposal concerns the picture. */
export interface Proposed {
  after: Sections
  box: Box | null
  added: number
  removed: number
  hand: Vec3[]
}

/** Up to this many regions are drawn again within the frame; more go to the background. */
const MOST_AT_ONCE = 8
/** How far beside the build one can start on the bare ground. */
const GROUND_REACH = 48
/** Milliseconds without an edit before the design is measured again. */
const TIGHTEN_AFTER = 300
/** What an empty design is framed as. */
const EMPTY_PLOT: Box = [0, 0, 0, 15, 7, 15]

export type ViewName = 'front' | 'back' | 'left' | 'right' | 'top' | 'bottom'

const QUARTER = Math.PI / 2
const VIEWS: Record<ViewName, [yaw: number, pitch: number]> = {
  front: [0, 0],
  back: [2 * QUARTER, 0],
  left: [QUARTER, 0],
  right: [-QUARTER, 0],
  top: [0, -QUARTER],
  bottom: [0, QUARTER],
}
const CORNER_VIEW: [yaw: number, pitch: number] = [-0.62, -0.42]

export class View implements Terrain {
  readonly viewport: Viewport
  /** Holds everything shown, a suggestion included. */
  readonly bounds = new Signal<Box | null>(null)
  /** How many blocks are shown. */
  readonly blocks = new Signal(0)
  readonly slice = new Signal<PickRange | null>(null)
  readonly parallel = new Signal(false)
  readonly review = new Signal<ReviewView>('before')
  /** The first full picture is on the screen. */
  readonly ready = new Signal(false)
  /** The camera or the blocks moved. */
  onMove: () => void = () => {}
  /** How many pixels at the top are under a card. */
  covered: () => number = () => 0

  readonly #doc: Doc
  readonly #main: RegionLayer
  readonly #mainLook: Look
  readonly #review: Review
  readonly #marks: Marks
  #controls: Controls | null = null
  #proposed: Proposed | null = null
  #opened = false
  #capsStale = false
  #tightening: ReturnType<typeof setTimeout> | undefined

  constructor(doc: Doc, canvas: HTMLCanvasElement) {
    this.#doc = doc
    this.viewport = new Viewport(canvas)
    this.#mainLook = this.viewport.makeLook()
    this.#main = new RegionLayer(doc.palette, this.#mainLook, doc.view)
    this.viewport.scene.add(this.#main.group)
    this.#review = new Review(doc, this.viewport, this.#main, this.#mainLook)
    this.#marks = new Marks(this.viewport, doc.palette)
    this.viewport.steps.push(() => this.#drawChanges())
    doc.onDirty = () => this.viewport.invalidate()
    doc.onDefine = (models, reset) => this.viewport.pool.define(models, reset)
  }

  /** Let the pointer move the camera, and hand the rest to the tools. */
  listen(surface: HTMLElement, hands: ToolHands): Controls {
    this.#controls = new Controls(this.viewport, surface, hands, this)
    this.#controls.onMove = () => this.onMove()
    return this.#controls
  }

  setTextures(pixels: Uint8Array<ArrayBuffer>): void {
    this.viewport.setTextures(pixels)
    this.viewport.warm(this.#mainLook)
  }

  // the blocks shown

  /** The design was loaded, for the first time or again. */
  open(): void {
    const first = !this.#opened
    this.#opened = true
    this.bringIn(() => (this.#main.sections = this.#doc.view))
    if (first) this.frame()
    this.viewport.invalidate()
  }

  /** The blocks on the screen: the design's own, or what a suggestion makes of them. */
  get sections(): Sections {
    return this.#main.sections
  }

  nameAt(cell: Vec3): string {
    return this.#doc.nameIn(this.sections, cell)
  }

  /** Something comes in that isn't drawn by hand: a view that was empty turns to it. */
  bringIn(change: () => void): void {
    const wasEmpty = this.bounds.value === null
    change()
    this.publish()
    if (wasEmpty && this.bounds.value !== null) this.frame()
  }

  /** A new suggestion or a new revision of it, or null when it is gone. The camera stays where it is. */
  propose(proposed: Proposed | null, view: ReviewView): void {
    this.#proposed = proposed
    this.#review.propose(proposed && proposed.after, proposed?.hand)
    this.showReview(view)
  }

  showReview(view: ReviewView): void {
    this.#review.show(view)
    this.review.value = this.#review.view
    this.publish()
  }

  /** Point out these blocks, or none. */
  mark(blocks: Sections): void {
    this.#marks.show(blocks)
  }

  publish(): void {
    const { bounds, blocks, loose } = this.#doc
    const extra = this.review.value === 'before' ? null : this.#proposed
    const box = extra ? around(bounds, extra.box) : bounds
    this.viewport.bounds = box
    if (String(box) !== String(this.bounds.value)) this.bounds.value = box
    this.blocks.value = extra ? blocks + extra.added - extra.removed : blocks
    clearTimeout(this.#tightening)
    if (!loose) return
    this.#tightening = setTimeout(() => {
      this.#doc.tighten()
      this.publish()
      this.viewport.invalidate()
    }, TIGHTEN_AFTER)
  }

  /** Part of every frame: bring the picture up to date with the blocks. */
  #drawChanges(): boolean {
    // Its blocks can be here before its textures; what changed is kept until both are.
    if (!this.#opened) return false
    const { dirty, shaded } = this.#doc
    if (dirty.size > 0) {
      this.#review.rebase()
      this.publish()
      if (dirty.size <= MOST_AT_ONCE && this.ready.value) {
        for (const region of dirty) {
          this.viewport.pool.supersede(this.#main, region)
          this.#main.drawNow(region)
        }
      } else {
        this.viewport.pool.request(this.#main, dirty, this.viewport.rig.position)
      }
      for (const region of dirty) shaded.delete(region)
      if (shaded.size > 0) this.viewport.pool.request(this.#main, shaded, this.viewport.rig.position)
      dirty.clear()
      shaded.clear()
      this.onMove()
      this.#capsStale = this.slice.value !== null
    }
    if (this.#capsStale) {
      this.#main.drawCaps()
      this.#capsStale = false
    }
    if (this.ready.value) return false
    if (this.viewport.pool.idle) this.ready.value = true
    return !this.ready.value
  }

  // the pointer

  pick(x: number, y: number): Hit | null {
    return this.viewport.pick(x, y, this.sections, this.#doc.palette)
  }

  /** The top of the empty cell just under the ground grid, near the build: something to put a first block on. */
  pickGround(x: number, y: number): Hit | null {
    const hit = this.#ground(x, y)
    if (hit === null || hit.point[1] > this.viewport.rig.position[1]) return null
    const box = this.#extent
    const near = (n: number, low: number, high: number) => n >= low - GROUND_REACH && n <= high + GROUND_REACH
    return near(hit.point[0], box[0], box[3]) && near(hit.point[2], box[2], box[5]) ? hit : null
  }

  /** Where the ray under a point meets the ground grid, from above or from below. */
  #ground(x: number, y: number): Hit | null {
    const level = this.#extent[1]
    const { origin, direction } = this.viewport.rig.ray(x, y)
    const distance = (level - origin[1]) / direction[1]
    if (!Number.isFinite(distance) || (distance < 0 && !this.viewport.rig.parallel)) return null
    const point: Vec3 = [origin[0] + direction[0] * distance, level, origin[2] + direction[2] * distance]
    return { cell: [Math.floor(point[0]), level - 1, Math.floor(point[2])], id: 0, face: 1, point, distance }
  }

  surfaceAt(x: number, y: number): Vec3 | null {
    return this.pick(x, y)?.point ?? null
  }

  depthAt(x: number, y: number): number {
    const { rig } = this.viewport
    const found = this.surfaceAt(x, y)
    if (found) return Math.hypot(...found.map((n, i) => n - rig.position[i]))
    const size = this.#diagonal
    const ground = this.#ground(x, y)?.distance ?? Infinity
    if (ground < size) return ground
    // Nothing there: as deep as the middle of the build, or some of its size when that is beside or behind us.
    return Math.max(this.#depthOfMiddle, size * 0.1)
  }

  get #depthOfMiddle(): number {
    const [{ position, basis }, box] = [this.viewport.rig, this.#extent]
    return basis.forward.reduce((sum, n, i) => sum + n * ((box[i] + box[i + 3] + 1) / 2 - position[i]), 0)
  }

  farthest(): number {
    return this.#diagonal * 5 + 200
  }

  // the camera

  get #extent(): Box {
    return this.bounds.value ?? EMPTY_PLOT
  }

  get #diagonal(): number {
    const box = this.#extent
    return Math.hypot(box[3] - box[0] + 1, box[4] - box[1] + 1, box[5] - box[2] + 1)
  }

  /** Show a box, or everything: as we look now, or from one of the six sides. */
  frame(box: Box = this.#extent, from?: ViewName): void {
    const { rig } = this.viewport
    this.viewport.measure()
    rig.covered = this.covered()
    if (this.ready.value) this.#fly(rig.framing(box, ...(from ? VIEWS[from] : [])))
    else Object.assign(rig, rig.framing(box, ...CORNER_VIEW))
  }

  /** Is this box in the picture, and not under a card? */
  sees(box: Box): boolean {
    this.viewport.rig.covered = this.covered()
    return this.viewport.rig.sees(box)
  }

  /** Show a box, opening the cut as far as that takes. */
  reveal(box: Box): void {
    this.uncover([box[1], box[4]])
    this.frame(box)
  }

  #fly(pose: Pose): void {
    const { rig } = this.viewport
    if (!rig.parallel) rig.reach = this.depthAt(rig.width / 2, rig.height / 2)
    this.#controls?.flyTo(pose)
  }

  /** Between perspective and parallel; what is in the middle of the picture keeps its size. */
  toggleParallel(): void {
    const { rig } = this.viewport
    const [x, y] = [rig.width / 2, rig.height / 2]
    if (rig.parallel) {
      const { forward } = rig.basis
      const depth = (this.surfaceAt(x, y) ?? rig.position).reduce((sum, n, i) => sum + (n - rig.position[i]) * forward[i], 0)
      const back = (depth || this.#depthOfMiddle) - rig.reach
      rig.position = rig.position.map((n, i) => n + forward[i] * back) as Vec3
    } else rig.reach = this.depthAt(x, y)
    rig.parallel = this.parallel.value = !this.parallel.value
    this.onMove()
    this.viewport.invalidate()
  }

  // the cut

  setSlice(range: PickRange | null): void {
    this.slice.value = range
    const shown = range ?? UNCUT
    this.viewport.setCut(shown)
    this.#main.cut(shown)
    this.#review.cut(shown)
    this.#marks.cut(shown)
    this.onMove()
    this.viewport.invalidate()
  }

  /** Cut off everything above the middle, or show it all again. */
  toggleSlice(): void {
    if (this.slice.value) return this.setSlice(null)
    const box = this.bounds.value
    if (box) this.setSlice({ bottom: box[1], top: Math.floor((box[1] + box[4]) / 2) })
  }

  moveSlice(edge: 'top' | 'bottom', by: number): void {
    const box = this.bounds.value
    if (!box) return
    const now = this.slice.value ?? { bottom: box[1], top: box[4] }
    const next = { ...now, [edge]: now[edge] + by }
    next.top = Math.min(Math.max(next.top, box[1]), box[4])
    next.bottom = Math.max(Math.min(next.bottom, box[4]), box[1])
    if (next.bottom > next.top) next[edge === 'top' ? 'bottom' : 'top'] = next[edge]
    this.setSlice(next)
  }

  /** Open the cut just far enough to see these heights. */
  uncover(heights: number[]): void {
    const now = this.slice.value
    if (!now) return
    const next = { bottom: Math.min(now.bottom, ...heights), top: Math.max(now.top, ...heights) }
    if (next.bottom !== now.bottom || next.top !== now.top) this.setSlice(next)
  }
}
