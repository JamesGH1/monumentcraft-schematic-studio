/** Blocks pointed out in the picture: drawn over in stripes, and faintly through whatever hides them. */

import type { Palette } from './palette.ts'
import type { PickRange } from './pick.ts'
import { RegionLayer } from './regions.ts'
import { ENDANGERED } from './review.ts'
import type { Viewport } from './viewport.ts'
import { differenceBox, regionsTouching, type Sections } from './world.ts'

const HIDDEN = 0.4

export class Marks {
  readonly #layers: RegionLayer[]
  readonly #viewport: Viewport
  #shown = false

  constructor(viewport: Viewport, palette: Palette) {
    this.#viewport = viewport
    const looks = [{ opacity: HIDDEN, through: true }, {}]
    this.#layers = looks.map((look) => {
      const layer = new RegionLayer(palette, viewport.makeLook({ wash: ENDANGERED, inFront: true, ...look }), new Map())
      viewport.scene.add(layer.group)
      return layer
    })
  }

  show(blocks: Sections): void {
    if (blocks.size === 0 && !this.#shown) return
    this.#shown = blocks.size > 0
    const { pool, rig } = this.#viewport
    const regions = new Set<number>()
    for (const [key, section] of blocks) regionsTouching(differenceBox(key, undefined, section)!, regions)
    for (const layer of this.#layers) {
      pool.forget(layer)
      layer.clear()
      layer.sections = blocks
      pool.request(layer, regions, rig.position)
      layer.drawCaps()
    }
    this.#viewport.invalidate()
  }

  cut(range: PickRange): void {
    for (const layer of this.#layers) layer.cut(range)
  }
}
