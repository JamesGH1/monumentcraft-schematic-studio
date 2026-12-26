/** What the left button does with each tool; selecting boxes is done here, building and copying next door. */

import type { ToolHands } from '../controls.ts'
import type { Editor } from '../editor.ts'
import { FACE_NORMALS } from '../palette.ts'
import { Signal } from '../signal.ts'
import { idOfState } from '../states.ts'
import type { Box, Vec3 } from '../world.ts'
import { Building, type BuildTool } from './building.ts'
import { Copying } from './copying.ts'
import { DIRECTIONS, heading, turned } from './directions.ts'
import { boxBetween, sizeOf } from './edits.ts'

export type ToolName = 'look' | 'select' | 'pick' | BuildTool
export const BUILDS: ReadonlySet<ToolName> = new Set(['place', 'erase', 'paint'])
const builds = (tool: ToolName): tool is BuildTool => BUILDS.has(tool)

export class Tools implements ToolHands {
  readonly building: Building
  readonly copying: Copying
  /** The first corner of a box, waiting for the second click. */
  readonly corner = new Signal<Vec3 | null>(null)

  readonly #editor: Editor
  #dragsBox = false
  #pointer: [number, number] | null = null

  constructor(editor: Editor) {
    this.#editor = editor
    this.building = new Building(editor)
    this.copying = new Copying(editor)
    editor.tool.on((tool) => {
      this.corner.value = null
      this.copying.stop()
      if (builds(tool)) editor.beginEdit()
      this.#aim()
    })
    editor.block.on(() => this.#aim())
  }

  // the pointer

  press(x: number, y: number, event: PointerEvent): boolean {
    const tool = this.#editor.tool.value
    this.#pointer = [x, y]
    if (this.copying.active) return false
    if (tool === 'select') return this.#pressSelect(x, y)
    return builds(tool) && this.building.press(tool, x, y, event.shiftKey)
  }

  drag(x: number, y: number, event: PointerEvent): void {
    this.#pointer = [x, y]
    if (!this.#dragsBox) return this.building.drag(x, y, event.shiftKey)
    const cell = this.#cellUnder(x, y)
    if (cell && this.corner.value) this.#editor.selection.value = boxBetween(this.corner.value, cell)
  }

  release(): void {
    if (!this.#dragsBox) return this.building.release()
    this.#dragsBox = false
    const box = this.#editor.selection.value
    // Let go on the block it began on: the next click sets the other corner.
    if (box && sizeOf(box).some((n) => n > 1)) this.corner.value = null
  }

  cancel(): void {
    this.#dragsBox = false
    this.building.cancel()
  }

  tap(x: number, y: number, event: PointerEvent): void {
    this.#pointer = [x, y]
    const { tool, selection } = this.#editor
    if (event.button === 1) return this.#pickBlock(x, y)
    if (this.copying.active) return void this.copying.setDown(event.shiftKey)
    if (tool.value === 'pick') return this.#pickBlock(x, y)
    if (tool.value === 'look') {
      const hit = this.#editor.view.pick(x, y)
      selection.value = hit && boxBetween(hit.cell, hit.cell)
    } else if (tool.value === 'select') {
      if (!this.#pressSelect(x, y)) selection.value = null
      this.#dragsBox = false
    } else if (this.press(x, y, event)) {
      // A finger: press and let go at once.
      this.release()
    }
  }

  hover(x: number, y: number): void {
    this.#pointer = [x, y]
    this.#aim()
  }

  leave(): void {
    this.#pointer = null
    this.#aim()
  }

  /** The camera or the blocks moved under a resting pointer. */
  refresh(): void {
    if (!this.building.busy && !this.#editor.controls?.dragging) this.#aim()
  }

  #aim(): void {
    const { hover, tool, selection } = this.#editor
    const places = tool.value === 'place' || this.copying.active
    const hit = this.#pointer && this.building.target(places ? 'place' : 'erase', ...this.#pointer)
    hover.value = hit
    if (this.copying.active) this.copying.carry(hit)
    else if (this.corner.value && this.#pointer) {
      const cell = this.#cellUnder(...this.#pointer)
      if (cell) selection.value = boxBetween(this.corner.value, cell)
    }
    void this.building.preview(tool.value === 'place' && !this.copying.active ? hit : null)
  }

  // selecting

  #pressSelect(x: number, y: number): boolean {
    const cell = this.#cellUnder(x, y)
    if (!cell) return false
    const first = this.corner.value
    this.corner.value = first ? null : cell
    this.#dragsBox = first === null
    this.#editor.selection.value = boxBetween(first ?? cell, cell)
    return true
  }

  /** The block under the pointer, or the cell on the bare ground, or once a corner is set the one at its height. */
  #cellUnder(x: number, y: number): Vec3 | null {
    const { view } = this.#editor
    const hit = view.pick(x, y)
    if (hit) return hit.cell
    const corner = this.corner.value
    if (!corner) {
      const ground = view.pickGround(x, y)
      return ground && [ground.cell[0], ground.cell[1] + 1, ground.cell[2]]
    }
    const { origin, direction } = view.viewport.rig.ray(x, y)
    const t = (corner[1] + 0.5 - origin[1]) / direction[1]
    if (!(t > 0) || t > 5000) return null
    return [Math.floor(origin[0] + direction[0] * t), corner[1], Math.floor(origin[2] + direction[2] * t)]
  }

  #pickBlock(x: number, y: number): void {
    const hit = this.#editor.view.pick(x, y)
    if (!hit) return
    const state = this.#editor.doc.name(hit.id)
    const standard = this.#editor.placeable.value.find(({ id }) => id === idOfState(state))
    this.#editor.choose(standard?.state ?? state)
  }

  // the keys

  /** Move the copy, or the selection, one step as we see it. */
  nudge(right: number, away: number, up: number): void {
    const by = this.#asSeen(right, away, up)
    if (this.copying.active) return this.copying.move(by)
    const box = this.#editor.selection.value
    if (box) this.#editor.selection.value = box.map((n, i) => n + by[i % 3]) as Box
  }

  /** Pull the side of the selection that lies in this direction outwards, or push it in. */
  stretch(right: number, away: number, up: number, inwards: boolean): void {
    const box = this.#editor.selection.value
    if (!box) return
    const next = [...box] as Box
    this.#asSeen(right, away, up).forEach((step, i) => {
      if (step !== 0) next[step > 0 ? i + 3 : i] += inwards ? -step : step
    })
    if (next[0] <= next[3] && next[1] <= next[4] && next[2] <= next[5]) this.#editor.selection.value = next
  }

  #asSeen(right: number, away: number, up: number): Vec3 {
    const facing = heading(this.#editor.view.viewport.rig.yaw)
    const [forward, beside] = [facing, turned(facing, 1)].map((side) => FACE_NORMALS[DIRECTIONS.indexOf(side)])
    return [0, 1, 2].map((i) => right * beside[i] + away * forward[i] + (i === 1 ? up : 0)) as Vec3
  }

  /** Let go of the innermost thing. */
  escape(): void {
    const { selection, tool } = this.#editor
    if (this.building.busy) this.building.cancel()
    else if (this.copying.active) this.copying.stop()
    else if (this.corner.value) {
      this.#dragsBox = false
      this.corner.value = null
      selection.value = null
    } else if (selection.value) selection.value = null
    else tool.value = 'look'
  }
}
