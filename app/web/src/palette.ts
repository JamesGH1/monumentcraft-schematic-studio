/** What the mesher and the picker need to know about each block state, as flat arrays indexed by state id. */

/** `[12 positions in 1/16 block, 8 uv 0..16, texture layer, cull face or -1, shade face, tint 0xRRGGBB]` */
export type BakedQuad = number[]

export interface BakedModel {
  cube: number[] | null
  solid: number
  layer: 0 | 1 | 2
  quads: BakedQuad[]
  /** Touching blocks of the same group (not 0) hide the faces between them: glass, leaves, water. */
  group: number
  /** Liquids: drawn instead of `cube` when the block above is not of the same group. */
  surface?: BakedQuad[]
}

export const EMPTY = 0
export const CUBE = 1
export const TEMPLATE = 2
/** A cube below its own kind, a template (its lowered surface) otherwise. */
export const LIQUID = 3

/** Faces are numbered `down up north south west east`; the opposite of `f` is `f ^ 1`. */
export const FACE_NORMALS: readonly (readonly [number, number, number])[] = [
  [0, -1, 0],
  [0, 1, 0],
  [0, 0, -1],
  [0, 0, 1],
  [-1, 0, 0],
  [1, 0, 0],
]

/** The in-plane axes (u, v) of a face as indices into x y z. */
export const FACE_AXES: readonly (readonly [number, number])[] = [
  [0, 2],
  [0, 2],
  [0, 1],
  [0, 1],
  [2, 1],
  [2, 1],
]

export const FACE_SHADE = [0.5, 1, 0.8, 0.8, 0.6, 0.6] as const

/** Vertex positions are whole numbers of 1/1024 block, texture positions of 1/32 texel. */
export const UNITS = 1024
export const UV_UNITS = 32

// Fields of one template quad in `Palette.quads`, after 12 positions and 8 uvs.
export const Q_LAYER = 20
export const Q_CULL = 21
export const Q_AO_FACE = 22
export const Q_ON_FACE = 23
export const Q_LIGHT = 24
export const Q_TINT = 25
export const Q_SIZE = 26

const STATES = 65536

export class Palette {
  readonly kind = new Uint8Array(STATES)
  readonly solid = new Uint8Array(STATES)
  readonly pass = new Uint8Array(STATES)
  readonly group = new Uint16Array(STATES)
  readonly cube = new Uint16Array(STATES * 6)
  readonly first = new Uint32Array(STATES)
  readonly count = new Uint16Array(STATES)
  quads = new Int32Array(4096 * Q_SIZE)

  #used = 0

  /** Forget every state, for a design whose ids mean something else. */
  reset(): void {
    this.kind.fill(EMPTY)
    this.solid.fill(0)
    this.group.fill(0)
    this.#used = 0
  }

  define(id: number, model: BakedModel): void {
    const quads = model.surface ?? model.quads
    this.kind[id] = model.surface ? LIQUID : model.cube ? CUBE : TEMPLATE
    this.solid[id] = model.solid
    this.pass[id] = model.layer
    this.group[id] = model.group
    if (model.cube) this.cube.set(model.cube, id * 6)
    this.first[id] = this.#used
    this.count[id] = quads.length
    for (const quad of quads) this.#add(quad)
  }

  #add(quad: BakedQuad): void {
    if ((this.#used + 1) * Q_SIZE > this.quads.length) {
      const bigger = new Int32Array(this.quads.length * 2)
      bigger.set(this.quads)
      this.quads = bigger
    }
    const at = this.#used++ * Q_SIZE
    const out = this.quads
    for (let i = 0; i < 12; i++) out[at + i] = Math.round((quad[i] * UNITS) / 16)
    for (let i = 0; i < 8; i++) out[at + 12 + i] = Math.round(quad[12 + i] * UV_UNITS)
    const shade = quad[22]
    const axis = [1, 2, 0][shade >> 1]
    const depth = out[at + axis]
    const flat = [1, 2, 3].every((corner) => out[at + corner * 3 + axis] === depth)
    out[at + Q_LAYER] = quad[20]
    out[at + Q_CULL] = quad[21]
    out[at + Q_AO_FACE] = flat ? shade : -1
    out[at + Q_ON_FACE] = depth === (shade & 1 ? UNITS : 0) ? 1 : 0
    out[at + Q_LIGHT] = Math.round(FACE_SHADE[shade] * 255)
    out[at + Q_TINT] = quad[23]
  }
}
