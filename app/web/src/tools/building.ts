/** Placing, erasing and painting: the see-through next block, and what a press and a drag do. */

import type { PendingEdit } from '../doc.ts'
import type { Editor } from '../editor.ts'
import { Ghost, UNTURNED } from '../ghost.ts'
import { FACE_AXES } from '../palette.ts'
import type { Hit } from '../pick.ts'
import type { Vec3 } from '../world.ts'
import { COMPASS, step } from './directions.ts'
import { patchCells, sectionsOf } from './edits.ts'
import { type Outcome, placeBlock, type Placed } from './placement.ts'
import { erased, repainted } from './reworking.ts'
import { Site } from './site.ts'

export type BuildTool = 'place' | 'erase' | 'paint'

/** A press must move this far before it does more than the block it hit. */
const STROKE_PIXELS = 6
/** Longer than this within one pointer event, in blocks, and it is a slip towards the horizon. */
const LONGEST_LEAP = 256

/** One press of a tool: it goes on over the same flat surface until let go. */
interface Stroke {
  tool: BuildTool
  first: Hit
  start: [number, number]
  spreading: boolean
  /** Where on the surface it was last. */
  last: Vec3
  /** With Shift it keeps to a line along this axis. */
  line: number | null
  /** Surface cells it has been over. */
  seen: Set<string>
  cells: Map<string, Placed>
  drawn: Promise<PendingEdit>[]
}

export class Building {
  readonly #editor: Editor
  readonly #site: Site
  readonly #ghost: Ghost
  #ghostShows = ''
  #stroke: Stroke | null = null

  constructor(editor: Editor) {
    this.#editor = editor
    this.#site = new Site(editor.doc, (id) => editor.derivedOf(id))
    this.#ghost = new Ghost(editor.view.viewport, editor.doc.palette, 0.6)
  }

  get busy(): boolean {
    return this.#stroke !== null
  }

  /** The block under a point, or the bare ground where a block can be placed. */
  target(tool: BuildTool, x: number, y: number): Hit | null {
    const { view } = this.#editor
    return view.pick(x, y) ?? (tool === 'place' ? view.pickGround(x, y) : null)
  }

  press(tool: BuildTool, x: number, y: number, shift: boolean): boolean {
    this.#editor.beginEdit()
    const hit = this.target(tool, x, y)
    if (!hit) return false
    const stroke: Stroke = {
      tool,
      first: hit,
      start: [x, y],
      spreading: false,
      last: hit.point,
      line: null,
      seen: new Set(),
      cells: new Map(),
      drawn: [],
    }
    this.#stroke = stroke
    const why = this.#extend(stroke, hit, shift)
    if (why) this.#editor.say(this.#isHidden(stroke, hit) ? 'The cut hides a block there. Raise the cut to see it.' : why)
    return true
  }

  drag(x: number, y: number, shift: boolean): void {
    const stroke = this.#stroke
    if (!stroke) return
    if (!stroke.spreading && Math.hypot(x - stroke.start[0], y - stroke.start[1]) < STROKE_PIXELS) return
    stroke.spreading = true
    const to = this.#onSurface(stroke, x, y)
    if (!to) return
    if (!shift) stroke.line = null
    const from = stroke.last
    const way = to.map((n, i) => n - from[i])
    const length = Math.max(...way.map(Math.abs))
    stroke.last = to
    if (length > LONGEST_LEAP) return
    const steps = Math.ceil(length * 2) || 1
    for (let i = 1; i <= steps; i++) {
      const hit = this.#hitAt(stroke, from.map((n, axis) => n + (way[axis] * i) / steps) as Vec3, shift)
      if (hit) this.#extend(stroke, hit, shift)
    }
  }

  release(): void {
    const stroke = this.#stroke
    this.#stroke = null
    if (stroke && stroke.cells.size > 0) void this.#send(stroke)
  }

  cancel(): void {
    const drawn = this.#stroke?.drawn ?? []
    this.#stroke = null
    for (const edit of drawn) void edit.then((done) => this.#editor.doc.withdraw(done))
  }

  async #send(stroke: Stroke): Promise<void> {
    const drawn = await Promise.all(stroke.drawn)
    const placed = [...stroke.cells.values()]
    const what = this.#editor.nameOf(placed[0].state)
    const label = { place: `Place ${what}`, erase: 'Erase', paint: `Paint ${what}` }[stroke.tool]
    const cells = placed.map(({ cell, state }) => [...cell, this.#editor.valueOf(state)] as [number, number, number, string])
    await this.#editor.apply(label, [{ op: 'set', cells }], drawn)
  }

  // along a surface

  /** Where the pointer is on the flat surface the stroke began on, whatever else has come under it. */
  #onSurface({ first }: Stroke, x: number, y: number): Vec3 | null {
    const { rig } = this.#editor.view.viewport
    const { origin, direction } = rig.ray(x, y)
    const axis = axisOf(first.face)
    const t = (first.point[axis] - origin[axis]) / direction[axis]
    if (!Number.isFinite(t) || (t < 0 && !rig.parallel)) return null
    return origin.map((n, i) => n + direction[i] * t) as Vec3
  }

  #hitAt(stroke: Stroke, point: Vec3, shift: boolean): Hit | null {
    const { first } = stroke
    const cell = point.map(Math.floor) as Vec3
    cell[axisOf(first.face)] = first.cell[axisOf(first.face)]
    if (shift) {
      const away = cell.map((n, i) => Math.abs(n - first.cell[i]))
      if (stroke.line === null && Math.max(...away) > 0) stroke.line = away.indexOf(Math.max(...away))
      cell.forEach((_, i) => {
        if (i === stroke.line) return
        cell[i] = first.cell[i]
        point[i] = first.point[i]
      })
    }
    const id = this.#editor.doc.idAt(cell)
    // On the bare ground there are no blocks to follow.
    if (id === 0 && first.id !== 0) return null
    return { ...first, cell, id, point }
  }

  /** Do the stroke's work on one more surface block. Says why when nothing comes of it. */
  #extend(stroke: Stroke, hit: Hit, shift: boolean): string | null {
    if (stroke.seen.has(String(hit.cell))) return null
    stroke.seen.add(String(hit.cell))
    const outcome = this.#result(stroke.tool, hit, shift)
    if ('why' in outcome) return outcome.why
    const now = this.#site.joined([...outcome.placed, ...this.#besides(stroke, outcome.placed)])
    for (const placed of now) stroke.cells.set(String(placed.cell), placed)
    stroke.drawn.push(this.#draw(now))
    if (stroke.tool === 'place') this.#editor.view.uncover(outcome.placed.map(({ cell }) => cell[1]))
    return null
  }

  /** What this stroke has put beside or under these blocks: it may join them. */
  #besides({ cells }: Stroke, placed: Placed[]): Placed[] {
    const fresh = new Set(placed.map(({ cell }) => String(cell)))
    const near = placed.flatMap(({ cell }) => [...COMPASS, 'down' as const].map((side) => String(step(cell, side))))
    return [...new Set(near)].filter((cell) => !fresh.has(cell)).flatMap((cell) => cells.get(cell) ?? [])
  }

  #result(tool: BuildTool, hit: Hit, shift: boolean): Outcome {
    const { block, doc } = this.#editor
    if (tool === 'erase') return { placed: erased(doc.name(hit.id), hit.cell, this.#site) }
    if (tool === 'paint') return repainted(block.value, doc.name(hit.id), hit.cell, this.#site)
    const { yaw, pitch } = this.#editor.view.viewport.rig
    return placeBlock(block.value, { ...hit, yaw, pitch, sneaking: shift }, this.#site)
  }

  async #draw(placed: Placed[]): Promise<PendingEdit> {
    const { doc } = this.#editor
    const states = placed.map(({ state }) => state)
    if (!states.every((state) => doc.canDraw(state))) await doc.prepare(states)
    return this.#editor.drawPatch(patchCells(placed.map(({ cell, state }) => ({ cell, id: doc.idOf(state) }))))
  }

  #isHidden({ tool }: Stroke, { cell, face }: Hit): boolean {
    const range = this.#editor.view.slice.value
    if (!range || tool !== 'place') return false
    return (face === 1 && cell[1] === range.top) || (face === 0 && cell[1] === range.bottom)
  }

  // the see-through next block

  async preview(hit: Hit | null): Promise<void> {
    const { doc, view } = this.#editor
    const outcome = hit && this.#result('place', hit, false)
    if (!outcome || 'why' in outcome) return this.#hideGhost()
    const placed = this.#site.joined(outcome.placed)
    const shows = JSON.stringify(placed)
    if (shows === this.#ghostShows) return
    this.#ghostShows = shows
    const states = placed.map(({ state }) => state)
    if (!states.every((state) => doc.canDraw(state))) await doc.prepare(states).catch(() => {})
    if (this.#ghostShows !== shows || !states.every((state) => doc.canDraw(state))) return
    const at = placed[0].cell
    const cells = placed.map(({ cell, state }) => ({ cell: cell.map((n, i) => n - at[i]) as Vec3, id: doc.idOf(state) }))
    this.#ghost.fill(sectionsOf(cells))
    this.#ghost.place(at, [1, 1, 1], UNTURNED)
    view.viewport.invalidate()
  }

  #hideGhost(): void {
    this.#ghostShows = ''
    this.#ghost.hide()
  }
}

const axisOf = (face: number) => 3 - FACE_AXES[face][0] - FACE_AXES[face][1]
