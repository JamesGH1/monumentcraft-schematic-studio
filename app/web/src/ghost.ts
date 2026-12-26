/** Blocks that aren't there yet, shown see-through: a copy looking for its place, or the next block. */

import type { Palette } from './palette.ts'
import { RegionLayer } from './regions.ts'
import { type Box, packKey, type Sections, unpackKey, type Vec3 } from './world.ts'
import type { Viewport } from './viewport.ts'

export interface Turn {
  /** Degrees clockwise, seen from above. */
  rotate: 0 | 90 | 180 | 270
  /** Applied before the rotation: `x` swaps east and west, `z` north and south. */
  mirror: 'x' | 'z' | null
}

export const UNTURNED: Turn = { rotate: 0, mirror: null }

/** A size after turning, and where the block at the origin's corner ends up relative to the new lowest corner. */
export function turnedSize([x, y, z]: Vec3, { rotate }: Turn): Vec3 {
  return rotate % 180 === 0 ? [x, y, z] : [z, y, x]
}

/** How far to move blocks turned about 0 0 0, so that the lowest corner of their box is there again. */
export function turnShift([x, , z]: Vec3, { rotate, mirror }: Turn): [number, number] {
  let [ax, az] = [mirror === 'x' ? -x : x, mirror === 'z' ? -z : z]
  for (let i = 0; i < rotate / 90; i++) [ax, az] = [-az, ax]
  return [Math.max(0, -ax), Math.max(0, -az)]
}

/** Regions meshed on the spot; more go to the background. */
const MOST_AT_ONCE = 12

export class Ghost {
  readonly #layer: RegionLayer
  readonly #viewport: Viewport

  constructor(viewport: Viewport, palette: Palette, opacity: number) {
    const look = viewport.makeLook({ opacity, wash: { colour: 0xffffff, amount: 0.12 }, inFront: true })
    this.#viewport = viewport
    this.#layer = new RegionLayer(palette, look, new Map())
    this.#layer.group.visible = false
    viewport.scene.add(this.#layer.group)
  }

  /** The blocks to show, with the lowest corner of their box at 0 0 0. */
  fill(blocks: Sections): void {
    const { pool, rig } = this.#viewport
    pool.forget(this.#layer)
    this.#layer.clear()
    this.#layer.sections = blocks
    const regions = new Set([...blocks.keys()].map((key) => packKey(...(unpackKey(key).map((n) => n >> 1) as Vec3))))
    if (regions.size > MOST_AT_ONCE) pool.request(this.#layer, regions, rig.position)
    else for (const region of regions) this.#layer.drawNow(region)
  }

  place(at: Vec3, size: Vec3, turn: Turn): void {
    const { group } = this.#layer
    const [dx, dz] = turnShift(size, turn)
    group.visible = true
    group.position.set(at[0] + dx, at[1], at[2] + dz)
    group.rotation.y = (-turn.rotate * Math.PI) / 180
    group.scale.set(turn.mirror === 'x' ? -1 : 1, 1, turn.mirror === 'z' ? -1 : 1)
  }

  hide(): void {
    this.#layer.group.visible = false
  }
}

export const boxAt = (at: Vec3, size: Vec3): Box => [
  ...at,
  at[0] + size[0] - 1,
  at[1] + size[1] - 1,
  at[2] + size[2] - 1,
]
