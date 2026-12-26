/** Carrying a copy of the selection about until it is set down. */

import type { Editor } from '../editor.ts'
import { boxAt, Ghost, type Turn, turnedSize, UNTURNED } from '../ghost.ts'
import { ACCENT, BoxMarker } from '../overlay.ts'
import { FACE_AXES } from '../palette.ts'
import type { Hit } from '../pick.ts'
import { Signal } from '../signal.ts'
import type { Box, Vec3 } from '../world.ts'
import { heading } from './directions.ts'
import { cutOut, sizeOf } from './edits.ts'

export interface Copy {
  from: Box
  turn: Turn
  at: Vec3
  /** Moved with the keys: the pointer no longer carries it. */
  pinned: boolean
}

export class Copying {
  /** What is being carried. */
  readonly copy = new Signal<Copy | null>(null)
  readonly #editor: Editor
  readonly #ghost: Ghost
  readonly #box = new BoxMarker(ACCENT, 0)
  /** The copy that was set down last, on its way or done: a second click there does nothing. */
  #laid: Copy | null = null

  constructor(editor: Editor) {
    this.#editor = editor
    this.#ghost = new Ghost(editor.view.viewport, editor.doc.palette, 0.75)
    editor.view.viewport.scene.add(this.#box.group)
    this.copy.on((copy) => {
      if (copy) this.#ghost.place(copy.at, sizeOf(copy.from), copy.turn)
      else this.#ghost.hide()
      this.#box.show(copy && boxAt(copy.at, turnedSize(sizeOf(copy.from), copy.turn)))
      editor.view.viewport.invalidate()
    })
  }

  get active(): boolean {
    return this.copy.value !== null
  }

  start(): void {
    const from = this.#editor.selection.value
    if (!from) return
    this.#editor.beginEdit()
    const blocks = cutOut(from, this.#editor.doc.view)
    if (blocks.size === 0) return this.#editor.say('There are no blocks in the selection to copy.')
    this.#ghost.fill(blocks)
    this.#laid = null
    this.copy.value = { from, turn: UNTURNED, at: [from[0], from[1], from[2]], pinned: false }
  }

  stop(): void {
    this.copy.value = null
  }

  /** The pointer is over this. */
  carry(hit: Hit | null): void {
    const copy = this.copy.value
    if (!copy || !hit || copy.pinned) return
    const at = restingPlace(hit, turnedSize(sizeOf(copy.from), copy.turn))
    if (String(at) !== String(copy.at)) this.copy.value = { ...copy, at }
  }

  move(by: Vec3): void {
    const copy = this.copy.value
    if (copy) this.copy.value = { ...copy, at: copy.at.map((n, i) => n + by[i]) as Vec3, pinned: true }
  }

  rotate(): void {
    const copy = this.copy.value
    if (!copy) return
    const rotate = ((copy.turn.rotate + 90) % 360) as Turn['rotate']
    this.copy.value = { ...copy, turn: { ...copy.turn, rotate } }
  }

  /** Mirror left and right as we see them. */
  mirror(): void {
    const copy = this.copy.value
    if (!copy) return
    const facingZ = /north|south/.test(heading(this.#editor.view.viewport.rig.yaw))
    const { rotate, mirror } = copy.turn
    // The mirror comes before the rotation, so a quarter turn swaps which axis it must flip.
    const axis = facingZ === (rotate % 180 === 0) ? 'x' : 'z'
    const turn: Turn =
      mirror === null
        ? { rotate, mirror: axis }
        : mirror === axis
          ? { rotate, mirror: null }
          : // Flipping both ways is half a turn.
            { rotate: ((rotate + 180) % 360) as Turn['rotate'], mirror: null }
    this.copy.value = { ...copy, turn }
  }

  /** Put the copy where its ghost is, and with `again` go on carrying it. */
  async setDown(again: boolean): Promise<void> {
    const copy = this.copy.value
    if (!copy || copy === this.#laid) return
    this.#laid = copy
    const { from, at, turn } = copy
    const done = await this.#editor.apply('Copy', [{ op: 'copy', box: from, to: at, ...turn, air: false }])
    if (!done) this.#laid = null
    if (!done || again) return
    if (this.copy.value?.from === from) this.stop()
    this.#editor.selection.value = boxAt(at, turnedSize(sizeOf(from), turn))
  }
}

/** Centred on the block it is held against, just outside the face. */
function restingPlace({ cell, face }: Hit, size: Vec3): Vec3 {
  const at = cell.map((n, i) => n - Math.floor((size[i] - 1) / 2)) as Vec3
  const [u, v] = FACE_AXES[face]
  const axis = 3 - u - v
  if (axis !== 1) at[1] = cell[1]
  at[axis] = face & 1 ? cell[axis] + 1 : cell[axis] - size[axis]
  return at
}
