/** Thin things drawn over the blocks: the block under the pointer, and boxes around a selection. */

import {
  BoxGeometry,
  EdgesGeometry,
  Group,
  LineBasicMaterial,
  LineSegments,
  Mesh,
  MeshBasicMaterial,
  PlaneGeometry,
  DoubleSide,
} from 'three'
import { FACE_NORMALS } from './palette.ts'
import type { Hit } from './pick.ts'
import type { Box } from './world.ts'

export const ACCENT = 0x4c9aff

const EDGES = new EdgesGeometry(new BoxGeometry())
/** How far boxes stand off the blocks they surround. */
const GAP = 0.01

/** A box with bright edges, faint where blocks are in front of them, and lightly tinted sides. */
export class BoxMarker {
  readonly group = new Group()

  constructor(colour: number, fill: number) {
    const line = (opacity: number, depthTest: boolean) =>
      new LineSegments(EDGES, new LineBasicMaterial({ color: colour, transparent: true, opacity, depthTest }))
    this.group.add(line(1, true), line(0.3, false))
    if (fill > 0) {
      const sides = new MeshBasicMaterial({
        color: colour,
        transparent: true,
        opacity: fill,
        depthWrite: false,
        side: DoubleSide,
      })
      this.group.add(new Mesh(new BoxGeometry(), sides))
    }
    this.group.renderOrder = 10
    for (const child of this.group.children) child.renderOrder = 10
    this.group.visible = false
  }

  show(box: Box | null): void {
    this.group.visible = box !== null
    if (box === null) return
    const size = [0, 1, 2].map((i) => box[i + 3] - box[i] + 1 + GAP * 2)
    this.group.scale.set(size[0], size[1], size[2])
    this.group.position.set((box[0] + box[3] + 1) / 2, (box[1] + box[4] + 1) / 2, (box[2] + box[5] + 1) / 2)
  }
}

/** The block under the pointer: its outline, and the side a click would hit. */
export class HoverMarker {
  readonly group = new Group()
  readonly #outline = new LineSegments(
    EDGES,
    new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.9 }),
  )
  readonly #side = new Mesh(
    new PlaneGeometry(),
    new MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.18, depthWrite: false, side: DoubleSide }),
  )

  constructor() {
    this.#outline.scale.setScalar(1 + GAP)
    this.group.add(this.#outline, this.#side)
    this.#outline.renderOrder = this.#side.renderOrder = 11
    this.group.visible = false
  }

  show(hit: Hit | null, withSide: boolean): void {
    this.group.visible = hit !== null
    if (hit === null) return
    const { cell, face } = hit
    this.group.position.set(cell[0] + 0.5, cell[1] + 0.5, cell[2] + 0.5)
    const [x, y, z] = FACE_NORMALS[face]
    this.#side.visible = withSide
    // Bare ground has a surface but no block to outline.
    this.#outline.visible = hit.id !== 0
    this.#side.position.set(x * 0.506, y * 0.506, z * 0.506)
    this.#side.rotation.set(y !== 0 ? Math.PI / 2 : 0, x !== 0 ? Math.PI / 2 : 0, 0)
  }
}
