/**
 * The open design as this page knows it. `base` is what the server last said; `view` is what is drawn: the same,
 * plus our own edits that the server hasn't answered yet.
 */

import { type BakedModel, Palette } from './palette.ts'
import {
  around,
  blockAt,
  type Box,
  boundsOf,
  differenceBox,
  isEmpty,
  regionsTouching,
  type Section,
  SECTION,
  type Sections,
  type Vec3,
} from './world.ts'

const INVISIBLE = new Set(['minecraft:air', 'minecraft:cave_air', 'minecraft:void_air'])
const UNTOUCHED = -1

/** New ids, or -1 where nothing changes, for each section an edit touches. */
export type Patch = Map<number, Int32Array>

export interface PendingEdit {
  patch: Patch
  /** The version that holds this edit, once the server has said so. */
  settledBy: number | null
}

export function patchSection(patch: Patch, key: number): Int32Array {
  let cells = patch.get(key)
  if (cells === undefined) patch.set(key, (cells = new Int32Array(SECTION ** 3).fill(UNTOUCHED)))
  return cells
}

export class Doc {
  readonly palette = new Palette()
  version = 0
  blocks = 0
  /** Holds every block; after blocks at its edge were removed it may be too large until `tighten`. */
  bounds: Box | null = null
  loose = false
  /** Regions whose picture is out of date. Whoever draws takes them out. */
  readonly dirty = new Set<number>()
  /** Regions where only the shadows are: they can wait a moment longer. */
  readonly shaded = new Set<number>()
  onDirty: () => void = () => {}
  /** New states were given a look: the background meshers must hear of them. */
  onDefine: (models: [number, BakedModel][], reset: boolean) => void = () => {}

  readonly #fetchModels: (states: string[]) => Promise<BakedModel[]>
  readonly #models = new Map<string, BakedModel>()
  readonly #ids = new Map<string, number>()
  readonly #names = new Map<number, string>()
  // The server numbers states from 0 up; ours, for states it hasn't named yet, go from the top down.
  #nextOwnId = 65535
  #base = new Map<number, Section>()
  #view = new Map<number, Section>()
  #pending: PendingEdit[] = []

  constructor(fetchModels: (states: string[]) => Promise<BakedModel[]>) {
    this.#fetchModels = fetchModels
  }

  get view(): Sections {
    return this.#view
  }

  name(id: number): string {
    return this.#names.get(id) ?? 'minecraft:air'
  }

  idAt(cell: Vec3): number {
    return blockAt(this.#view, ...cell)
  }

  nameAt(x: number, y: number, z: number): string {
    return this.name(blockAt(this.#view, x, y, z))
  }

  nameIn(sections: Sections, [x, y, z]: Vec3): string {
    return this.name(blockAt(sections, x, y, z))
  }

  /** Makes sure these states can be drawn. */
  async prepare(states: string[]): Promise<void> {
    const missing = [...new Set(states)].filter((state) => !this.#models.has(state) && !INVISIBLE.has(state))
    if (missing.length === 0) return
    const models = await this.#fetchModels(missing)
    missing.forEach((state, i) => this.#models.set(state, models[i]))
  }

  canDraw(state: string): boolean {
    return INVISIBLE.has(state) || this.#models.has(state)
  }

  /** The id of a state, a temporary one if the server hasn't used it yet. Needs `prepare` first. */
  idOf(state: string): number {
    if (INVISIBLE.has(state)) return 0
    const known = this.#ids.get(state)
    if (known !== undefined) return known
    const id = this.#nextOwnId--
    this.#define([[id, state]])
    return id
  }

  #define(states: [number, string][], reset = false): void {
    if (reset) this.palette.reset()
    const models: [number, BakedModel][] = []
    for (const [id, state] of states) {
      this.#ids.set(state, id)
      this.#names.set(id, state)
      const model = this.#models.get(state)
      if (model === undefined) continue
      this.palette.define(id, model)
      models.push([id, model])
    }
    this.onDefine(models, reset)
  }

  /** Start again from what the server has. Edits it never answered are gone. */
  async load(version: number, names: string[], sections: Map<number, Section>): Promise<void> {
    await this.prepare(names)
    this.#ids.clear()
    this.#names.clear()
    this.#nextOwnId = 65535
    this.#define([...names.entries()], true)
    this.version = version
    this.#pending = []
    this.#base = sections
    const before = this.#view
    this.#view = new Map(sections)
    for (const key of new Set([...before.keys(), ...sections.keys()])) {
      const box = differenceBox(key, before.get(key), sections.get(key))
      if (box) regionsTouching(box, this.dirty, this.shaded)
    }
    this.#measure()
  }

  async learn(first: number, names: string[]): Promise<void> {
    await this.prepare(names)
    this.#define(names.map((name, i) => [first + i, name]))
  }

  /** What the server says these sections hold now. */
  receive(version: number, sections: Map<number, Section>): void {
    this.version = version
    for (const [key, section] of sections) {
      if (isEmpty(section)) this.#base.delete(key)
      else this.#base.set(key, section)
    }
    this.#refresh(sections.keys())
    this.#dropSettled()
  }

  /** Draw an edit at once. Call `settle` or `withdraw` when the server has answered. */
  edit(patch: Patch): PendingEdit {
    const edit: PendingEdit = { patch, settledBy: null }
    this.#pending.push(edit)
    this.#refresh(patch.keys())
    return edit
  }

  settle(edit: PendingEdit, version: number): void {
    edit.settledBy = version
    this.#dropSettled()
  }

  withdraw(edit: PendingEdit): void {
    this.#pending = this.#pending.filter((other) => other !== edit)
    this.#refresh(edit.patch.keys())
  }

  #dropSettled(): void {
    const settled = this.#pending.filter((edit) => edit.settledBy !== null && edit.settledBy <= this.version)
    for (const edit of settled) this.withdraw(edit)
  }

  #refresh(keys: Iterable<number>): void {
    for (const key of keys) {
      const before = this.#view.get(key)
      let after = this.#base.get(key)
      for (const { patch } of this.#pending) {
        const cells = patch.get(key)
        if (cells) after = overlay(after, cells)
      }
      const box = differenceBox(key, before, after)
      if (box === null) continue
      this.blocks += countBlocks(after) - countBlocks(before)
      if (after === undefined || isEmpty(after)) this.#view.delete(key)
      else this.#view.set(key, after)
      regionsTouching(box, this.dirty, this.shaded)
      if (!liesInside(box, this.bounds)) {
        this.bounds = around(this.bounds, box)
        this.loose = true
      }
    }
    if (this.dirty.size === 0) return
    this.onDirty()
  }

  /** Measures the design afresh: some milliseconds for a big one. */
  tighten(): void {
    this.bounds = boundsOf(this.#view)
    this.loose = false
  }

  #measure(): void {
    this.blocks = 0
    for (const section of this.#view.values()) this.blocks += countBlocks(section)
    this.tighten()
    this.onDirty()
  }
}

/** Strictly inside: a change there can't make the outer box larger or smaller. */
const liesInside = (box: Box, outer: Box | null): boolean =>
  outer !== null && [0, 1, 2].every((i) => box[i] > outer[i] && box[i + 3] < outer[i + 3])

function overlay(section: Section | undefined, cells: Int32Array): Section {
  const out = section === undefined ? new Uint16Array(cells.length) : section.slice()
  for (let i = 0; i < cells.length; i++) if (cells[i] !== UNTOUCHED) out[i] = cells[i]
  return out
}

function countBlocks(section: Section | undefined): number {
  let n = 0
  if (section) for (let i = 0; i < section.length; i++) if (section[i] !== 0) n++
  return n
}
