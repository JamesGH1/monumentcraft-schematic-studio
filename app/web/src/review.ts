/** Shows what a proposal would do: the design before, after, or the difference between the two. */

import type { Doc } from './doc.ts'
import type { PickRange } from './pick.ts'
import { type Look, RegionLayer } from './regions.ts'
import { setWash, type Viewport, type Wash } from './viewport.ts'
import {
  differenceBox,
  indexOf,
  isEmpty,
  regionsTouching,
  type Section,
  sectionOf,
  type Sections,
  type Vec3,
} from './world.ts'

export type ReviewView = 'before' | 'after' | 'difference'

type Kind = 'added' | 'changed' | 'removed' | 'hand'

/** James's own edits that something else would take away or has overtaken. */
export const ENDANGERED: Wash = { colour: 0xffc247, amount: 0.82, grey: true, striped: true }

// Told apart by how light they are as well as by their colour, for eyes that see red and green alike.
const TINTS: Record<Kind, Wash> = {
  added: { colour: 0x6be08a, amount: 0.72, grey: true },
  changed: { colour: 0x8f7cf0, amount: 0.72, grey: true },
  removed: { colour: 0xd8362f, amount: 0.8, grey: true },
  hand: ENDANGERED,
}
const FADED: Wash = { colour: 0x4a4e54, amount: 0.6, grey: true }

export class Review {
  readonly #doc: Doc
  readonly #viewport: Viewport
  readonly #main: RegionLayer
  readonly #mainLook: Look
  readonly #layers: Record<Kind, RegionLayer>
  #after: Sections | null = null
  #hand: Vec3[] = []
  #view: ReviewView = 'before'

  constructor(doc: Doc, viewport: Viewport, main: RegionLayer, mainLook: Look) {
    this.#doc = doc
    this.#viewport = viewport
    this.#main = main
    this.#mainLook = mainLook
    const layer = (wash: Wash, opacity = 1) => {
      const made = new RegionLayer(doc.palette, viewport.makeLook({ wash, opacity, inFront: true }), new Map())
      viewport.scene.add(made.group)
      return made
    }
    this.#layers = {
      added: layer(TINTS.added),
      changed: layer(TINTS.changed),
      removed: layer(TINTS.removed, 0.5),
      hand: layer(TINTS.hand),
    }
  }

  get view(): ReviewView {
    return this.#view
  }

  /**
   * The full sections of a proposal or of its new revision, or null when it is gone; `hand` are the cells of
   * James's own that it would replace. What is on the screen stays there until the new picture is ready.
   */
  propose(after: Sections | null, hand: Vec3[] = []): void {
    const before = this.#after
    this.#after = after
    this.#hand = hand
    if (after === null) this.#view = 'before'
    this.#redraw(new Set([...(before?.keys() ?? []), ...(after?.keys() ?? [])]))
  }

  show(view: ReviewView): void {
    const next = this.#after ? view : 'before'
    if (next === this.#view) return
    this.#view = next
    this.#redraw(this.#after?.keys() ?? [])
  }

  #redraw(keys: Iterable<number>): void {
    const before = this.#main.sections
    this.#main.sections = this.#view === 'before' ? this.#doc.view : this.#proposed()
    for (const key of keys) {
      const box = differenceBox(key, before.get(key), this.#main.sections.get(key))
      if (box) regionsTouching(box, this.#doc.dirty)
    }
    setWash(this.#mainLook, this.#view === 'difference' ? FADED : undefined)
    this.#fillLayers()
    this.#viewport.invalidate()
  }

  /** The design changed underneath. */
  rebase(): void {
    if (this.#view !== 'before') this.#main.sections = this.#proposed()
  }

  cut(range: PickRange): void {
    for (const layer of Object.values(this.#layers)) layer.cut(range)
  }

  #proposed(): Sections {
    const out = new Map(this.#doc.view)
    for (const [key, section] of this.#after!) {
      if (isEmpty(section)) out.delete(key)
      else out.set(key, section)
    }
    return out
  }

  #fillLayers(): void {
    const split: Record<Kind, Map<number, Section>> = {
      added: new Map(),
      changed: new Map(),
      removed: new Map(),
      hand: new Map(),
    }
    if (this.#view === 'difference') {
      const hand = Map.groupBy(this.#hand, (cell) => sectionOf(...cell))
      for (const [key, after] of this.#after!) {
        const own = new Set(hand.get(key)?.map((cell) => indexOf(...cell)))
        splitSection(key, this.#doc.view.get(key), after, own, split)
      }
    }
    for (const kind of Object.keys(split) as Kind[]) {
      const layer = this.#layers[kind]
      const regions = new Set<number>()
      for (const [key, section] of split[kind]) regionsTouching(differenceBox(key, undefined, section)!, regions)
      this.#viewport.pool.forget(layer)
      layer.keep(regions)
      // What is gone stands on its own; the rest is drawn where it can be seen among the blocks around it.
      const alone = kind === 'removed' || kind === 'hand'
      layer.sections = alone ? split[kind] : this.#main.sections
      layer.only = split[kind]
      this.#viewport.pool.request(layer, regions, this.#viewport.rig.position)
      layer.drawCaps()
    }
  }
}

function splitSection(
  key: number,
  before: Section | undefined,
  after: Section,
  hand: ReadonlySet<number>,
  into: Record<Kind, Map<number, Section>>,
): void {
  for (let i = 0; i < after.length; i++) {
    const [was, is] = [before?.[i] ?? 0, after[i]]
    if (was === is) continue
    const kind = hand.has(i) ? 'hand' : was === 0 ? 'added' : is === 0 ? 'removed' : 'changed'
    let section = into[kind].get(key)
    if (section === undefined) into[kind].set(key, (section = new Uint16Array(after.length)))
    section[i] = is || was
  }
}
