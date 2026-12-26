/**
 * Turns one 32x32x32 region into quads. Full cubes go through binary greedy meshing: 32 cells are tested at a
 * time as the bits of a word, then equal neighbours are merged. Everything else is copied from its baked model.
 *
 * A vertex is four 32-bit words (see `shaders.ts` for the reading side):
 *   0  x | y << 16                 position in 1/1024 block, plus BIAS
 *   1  z | layer << 16 | face << 29    face 0..5 for merged cube faces, 7 for template quads
 *   2  u | su << 15 | v << 16 | sv << 31    in 1/32 texel; su, sv: which way "outwards" is in the face's plane
 *   3  red | green << 8 | blue << 16 | light << 24
 */

import {
  CUBE,
  EMPTY,
  FACE_AXES,
  FACE_NORMALS,
  FACE_SHADE,
  LIQUID,
  type Palette,
  Q_AO_FACE,
  Q_CULL,
  Q_LAYER,
  Q_LIGHT,
  Q_ON_FACE,
  Q_SIZE,
  Q_TINT,
  TEMPLATE,
  UNITS,
  UV_UNITS,
} from './palette.ts'
import { packKey, PADDED as P, REGION as N, type Sections, unpackKey } from './world.ts'

export const WORDS_PER_QUAD = 16
export const BIAS = 2 * UNITS
const TILE = 16 * UV_UNITS
const NOT_CUBE_FACE = 7

export interface Mesh {
  /** Quads of the three passes one after the other: opaque, cutout, translucent. */
  data: Uint32Array<ArrayBuffer>
  /** Number of quads in each pass. */
  counts: [number, number, number]
}

// How much light is left at a corner with 0 to 3 occluding neighbours.
const AO_LIGHT = [1, 0.82, 0.68, 0.56]

// Eight neighbours in a face's plane (bit 0..7: v-1 row left to right, v row left and right, v+1 row) to four
// two-bit corners: (u-,v-), (u+,v-), (u+,v+), (u-,v+).
const AO_CORNERS = new Uint8Array(256).map((_, around) => {
  const bit = (n: number) => (around >> n) & 1
  const corner = (side1: number, side2: number, diagonal: number) =>
    bit(side1) && bit(side2) ? 3 : bit(side1) + bit(side2) + bit(diagonal)
  return corner(3, 1, 0) | (corner(4, 1, 2) << 2) | (corner(4, 6, 7) << 4) | (corner(3, 6, 5) << 6)
})
// Whether a face with these corners can be stretched along u (bit 0) and v (bit 1) without changing its look.
const AO_STRETCH = new Uint8Array(256).map((_, ao) => {
  const [a, b, c, d] = [ao & 3, (ao >> 2) & 3, (ao >> 4) & 3, ao >> 6]
  return (a === b && c === d ? 1 : 0) | (a === d && b === c ? 2 : 0)
})
const CUBE_LIGHT = FACE_SHADE.map((shade) => AO_LIGHT.map((light) => Math.round(shade * light * 255)))

// Faces whose corners (u0,v0) (u1,v0) (u1,v1) (u0,v1) run clockwise seen from outside, so must be reversed.
const REVERSED = [false, true, true, false, false, true]
// Whether texture u and v run against the face's own axes.
const FLIP_U = [false, false, true, false, false, true]
const FLIP_V = [true, false, true, true, true, true]

/** A growing list of quads, kept between runs so that meshing allocates only its result. */
class QuadBuffer {
  words = new Uint32Array(1024 * WORDS_PER_QUAD)
  length = 0

  /** Room for one more quad; returns where it starts. */
  next(): number {
    const at = this.length
    this.length += WORDS_PER_QUAD
    if (this.length > this.words.length) {
      const bigger = new Uint32Array(this.words.length * 2)
      bigger.set(this.words)
      this.words = bigger
    }
    return at
  }
}

const passes = [new QuadBuffer(), new QuadBuffer(), new QuadBuffer()] as const

// Rows of cells along x as bits, indexed (y+1)*P + (z+1).
const cubeRows = new Uint32Array(P * P)
const groupRows = new Uint32Array(P * P)
// Full opaque cells, seen from x-1 (bit x tells about cell x-1), from x and from x+1: the source of AO.
const fullLeft = new Uint32Array(P * P)
const fullHere = new Uint32Array(P * P)
const fullRight = new Uint32Array(P * P)
// hides[f]: cells whose neighbour towards f, if it is in this row, hides their face f.
const hides = Array.from({ length: 6 }, () => new Uint32Array(P * P))
const templates = new Uint32Array(N * N * N)
let templateCount = 0

// The visible faces of one direction: for each plane, 32 rows (v) of 32 bits (u).
const planes = new Uint32Array(N * N)
const keys = new Uint32Array(N * N)
const rowWords = new Uint32Array(N)

let cells: Uint16Array
let palette: Palette
let chosen: Uint16Array | null

/** With `only` (cells like `padded`, 0 for no), the others still hide faces and cast shadows but aren't drawn. */
export function meshRegion(padded: Uint16Array, states: Palette, only: Uint16Array | null = null): Mesh {
  cells = padded
  chosen = only
  palette = states
  for (const pass of passes) pass.length = 0
  scan()
  for (let f = 0; f < 4; f++) meshRowFaces(f)
  meshSideFaces(4)
  meshSideFaces(5)
  for (let i = 0; i < templateCount; i++) meshTemplate(templates[i])
  return collect()
}

/** The three passes as one exactly sized array. */
function collect(): Mesh {
  const [opaque, cutout, translucent] = passes
  const data = new Uint32Array(opaque.length + cutout.length + translucent.length)
  data.set(opaque.words.subarray(0, opaque.length))
  data.set(cutout.words.subarray(0, cutout.length), opaque.length)
  data.set(translucent.words.subarray(0, translucent.length), opaque.length + cutout.length)
  const quads = (pass: QuadBuffer) => pass.length / WORDS_PER_QUAD
  return { data, counts: [quads(opaque), quads(cutout), quads(translucent)] }
}

/** Reads every cell once into the bit rows, and lists the cells that aren't cubes. */
function scan(): void {
  const { kind, solid, group } = palette
  templateCount = 0
  for (let y = 0; y < P; y++) {
    for (let z = 0; z < P; z++) {
      const row = y * P + z
      const start = row * P
      const inside = y > 0 && y <= N && z > 0 && z <= N
      let full = 0
      let cube = 0
      let grouped = 0
      let partial = false
      for (let x = 0; x < 32; x++) {
        const id = cells[start + x]
        if (id === EMPTY) continue
        const mask = solid[id]
        if (mask === 63) full |= 1 << x
        else if (mask !== 0) partial = true
        if (chosen === null || chosen[start + x] !== 0) {
          if (kind[id] === CUBE || (inside && isDeepLiquid(id, start + x))) cube |= 1 << x
          else if (inside && x > 0) templates[templateCount++] = start + x
        }
        if (group[id] !== 0) grouped |= 1 << x
      }
      const id31 = cells[start + 32]
      const id32 = cells[start + 33]
      const mask31 = solid[id31]
      const mask32 = solid[id32]
      if (inside) {
        cubeRows[row] = cube >>> 1
        if (id31 !== EMPTY && (chosen === null || chosen[start + 32] !== 0)) {
          if (kind[id31] === CUBE || isDeepLiquid(id31, start + 32)) cubeRows[row] |= 1 << 31
          else templates[templateCount++] = start + 32
        }
        groupRows[row] = (grouped >>> 1) | (group[id31] !== 0 ? 1 << 31 : 0)
      }
      const here = (full >>> 1) | (mask31 === 63 ? 1 << 31 : 0)
      const right = (here >>> 1) | (mask32 === 63 ? 1 << 31 : 0)
      fullLeft[row] = full
      fullHere[row] = here
      fullRight[row] = right
      hides[0][row] = hides[1][row] = hides[2][row] = hides[3][row] = here
      hides[4][row] = full
      hides[5][row] = right
      if (partial || (mask31 !== 0 && mask31 !== 63) || (mask32 !== 0 && mask32 !== 63)) scanPartial(row, start)
    }
  }
}

function isDeepLiquid(id: number, cell: number): boolean {
  return palette.kind[id] === LIQUID && palette.group[cells[cell + P * P]] === palette.group[id]
}

/** Adds the cells of a row that are solid on some faces only, such as slabs and stairs. */
function scanPartial(row: number, start: number): void {
  const { solid } = palette
  for (let x = -1; x <= N; x++) {
    const mask = solid[cells[start + x + 1]]
    if (mask === 0 || mask === 63) continue
    if (x >= 0 && x < N) for (let f = 0; f < 4; f++) if ((mask >> (f ^ 1)) & 1) hides[f][row] |= 1 << x
    if (x < N - 1 && mask & 32) hides[4][row] |= 1 << (x + 1)
    if (x > 0 && mask & 16) hides[5][row] |= 1 << (x - 1)
  }
}

/** Faces down, up, north and south: whole rows along x are compared with a neighbouring row. */
function meshRowFaces(f: number): void {
  const vertical = f < 2
  const step = (f & 1 ? 1 : -1) * (vertical ? P : 1)
  const covering = hides[f]
  for (let plane = 0; plane < N; plane++) {
    let any = 0
    for (let v = 0; v < N; v++) {
      const row = vertical ? (plane + 1) * P + v + 1 : (v + 1) * P + plane + 1
      let visible = cubeRows[row] & ~covering[row + step]
      if (visible & groupRows[row]) visible = hideSameGroup(visible, row, step * P)
      rowWords[v] = visible
      any |= visible
    }
    if (any === 0) continue
    for (let v = 0; v < N; v++) {
      if (rowWords[v] === 0) continue
      const row = vertical ? (plane + 1) * P + v + 1 : (v + 1) * P + plane + 1
      keyRow(f, v, row, row + step, vertical ? 1 : P)
    }
    mergePlane(f, plane, rowWords, 0)
  }
}

/** Clears the bits of cells whose neighbour, `offset` cells further, belongs to the same group. */
function hideSameGroup(visible: number, row: number, offset: number): number {
  const { group } = palette
  let left = visible & groupRows[row]
  while (left !== 0) {
    const x = 31 - Math.clz32(left & -left)
    left &= left - 1
    const at = row * P + x + 1
    if (group[cells[at]] === group[cells[at + offset]]) visible &= ~(1 << x)
  }
  return visible
}

/** What each visible face of a row looks like: texture layer, corner shadows and pass in one number. */
function keyRow(f: number, v: number, row: number, front: number, across: number): void {
  const { cube, pass } = palette
  const [a, b, c] = [fullLeft[front - across], fullHere[front - across], fullRight[front - across]]
  const [d, e] = [fullLeft[front], fullRight[front]]
  const [g, h, i] = [fullLeft[front + across], fullHere[front + across], fullRight[front + across]]
  const shadowed = a | b | c | d | e | g | h | i
  let left = rowWords[v]
  while (left !== 0) {
    const u = 31 - Math.clz32(left & -left)
    left &= left - 1
    const id = cells[row * P + u + 1]
    let key = cube[id * 6 + f] | (pass[id] << 24)
    if ((shadowed >>> u) & 1) {
      const around =
        ((a >>> u) & 1) |
        (((b >>> u) & 1) << 1) |
        (((c >>> u) & 1) << 2) |
        (((d >>> u) & 1) << 3) |
        (((e >>> u) & 1) << 4) |
        (((g >>> u) & 1) << 5) |
        (((h >>> u) & 1) << 6) |
        (((i >>> u) & 1) << 7)
      key |= AO_CORNERS[around] << 16
    }
    keys[v * N + u] = key
  }
}

/** Faces west and east: visible bits are turned so that each plane has its own 32 rows along z. */
function meshSideFaces(f: number): void {
  const { cube, pass } = palette
  const covering = hides[f]
  const beside = f === 4 ? fullLeft : fullRight
  let used = 0
  planes.fill(0)
  for (let y = 0; y < N; y++) {
    for (let z = 0; z < N; z++) {
      const row = (y + 1) * P + z + 1
      let visible = cubeRows[row] & ~covering[row]
      if (visible & groupRows[row]) visible = hideSameGroup(visible, row, f === 4 ? -1 : 1)
      used |= visible
      while (visible !== 0) {
        const x = 31 - Math.clz32(visible & -visible)
        visible &= visible - 1
        planes[x * N + y] |= 1 << z
      }
    }
  }
  for (let plane = 0; plane < N; plane++) {
    if (((used >>> plane) & 1) === 0) continue
    for (let y = 0; y < N; y++) {
      let left = planes[plane * N + y]
      while (left !== 0) {
        const z = 31 - Math.clz32(left & -left)
        left &= left - 1
        const row = (y + 1) * P + z + 1
        const id = cells[row * P + plane + 1]
        const around =
          ((beside[row - P - 1] >>> plane) & 1) |
          (((beside[row - P] >>> plane) & 1) << 1) |
          (((beside[row - P + 1] >>> plane) & 1) << 2) |
          (((beside[row - 1] >>> plane) & 1) << 3) |
          (((beside[row + 1] >>> plane) & 1) << 4) |
          (((beside[row + P - 1] >>> plane) & 1) << 5) |
          (((beside[row + P] >>> plane) & 1) << 6) |
          (((beside[row + P + 1] >>> plane) & 1) << 7)
        keys[y * N + z] = cube[id * 6 + f] | (AO_CORNERS[around] << 16) | (pass[id] << 24)
      }
    }
    mergePlane(f, plane, planes, plane * N)
  }
}

/** Covers the visible bits of a plane with as few equal rectangles as a greedy walk finds. Clears the bits. */
function mergePlane(f: number, plane: number, rows: Uint32Array, first: number): void {
  for (let v = 0; v < N; v++) {
    while (rows[first + v] !== 0) {
      const word = rows[first + v]
      const u = 31 - Math.clz32(word & -word)
      const key = keys[v * N + u]
      const stretch = AO_STRETCH[(key >>> 16) & 255]
      let width = 1
      if (stretch & 1) {
        while (u + width < N && (word >>> (u + width)) & 1 && keys[v * N + u + width] === key) width++
      }
      const bits = (width === 32 ? 0xffffffff : ((1 << width) - 1) << u) >>> 0
      let height = 1
      if (stretch & 2) {
        grow: while (v + height < N && (rows[first + v + height] & bits) >>> 0 === bits) {
          const at = (v + height) * N + u
          for (let i = 0; i < width; i++) if (keys[at + i] !== key) break grow
          height++
        }
      }
      for (let i = 0; i < height; i++) rows[first + v + i] &= ~bits
      emitCube(f, plane, u, v, width, height, key)
    }
  }
}

function emitCube(f: number, plane: number, u: number, v: number, width: number, height: number, key: number): void {
  const buffer = passes[key >>> 24]
  const at = buffer.next()
  const { words } = buffer
  const depth = (plane + (f & 1)) * UNITS + BIAS
  const low = u * UNITS + BIAS
  const high = (u + width) * UNITS + BIAS
  const near = v * UNITS + BIAS
  const far = (v + height) * UNITS + BIAS
  const tag = (((key & 0xffff) << 16) | (f << 29)) >>> 0
  const ao = (key >>> 16) & 255
  const light = CUBE_LIGHT[f]
  const lights = [light[ao & 3], light[(ao >> 2) & 3], light[(ao >> 4) & 3], light[ao >> 6]]
  // Split the quad along the diagonal that keeps corner shadows round.
  const turn = lights[0] + lights[2] > lights[1] + lights[3] ? 1 : 0
  for (let i = 0; i < 4; i++) {
    const corner = ((REVERSED[f] ? 3 - i : i) + turn) & 3
    const right = corner === 1 || corner === 2
    const top = corner >= 2
    const a = right ? high : low
    const b = top ? far : near
    const s = right !== FLIP_U[f] ? width * TILE : 0
    const t = top !== FLIP_V[f] ? height * TILE : 0
    const to = at + i * 4
    if (f < 2) {
      words[to] = a | (depth << 16)
      words[to + 1] = b | tag
    } else if (f < 4) {
      words[to] = a | (b << 16)
      words[to + 1] = depth | tag
    } else {
      words[to] = depth | (b << 16)
      words[to + 1] = a | tag
    }
    words[to + 2] = s | (right ? 0x8000 : 0) | (t << 16) | (top ? 0x80000000 : 0)
    words[to + 3] = 0xffffff | (lights[corner] << 24)
  }
}

/** Whether the cell at these region coordinates (-1..32) is a full opaque block. */
function isFull(x: number, y: number, z: number): number {
  const row = (y + 1) * P + z + 1
  return x < 31 ? (fullLeft[row] >>> (x + 1)) & 1 : (fullRight[row] >>> (x - 1)) & 1
}

const corners = [0, 0, 0, 0]
const beside: [number, number, number] = [0, 0, 0]

/** Light at the four corners of a cell's face, from the cells in front of it (or beside it, for inner faces). */
function faceCorners(f: number, x: number, y: number, z: number, onFace: boolean): void {
  const normal = FACE_NORMALS[f]
  const [u, v] = FACE_AXES[f]
  const reach = onFace ? 1 : 0
  let around = 0
  let bit = 0
  for (let dv = -1; dv <= 1; dv++) {
    for (let du = -1; du <= 1; du++) {
      if (du === 0 && dv === 0) continue
      beside[0] = x + normal[0] * reach
      beside[1] = y + normal[1] * reach
      beside[2] = z + normal[2] * reach
      beside[u] += du
      beside[v] += dv
      around |= isFull(beside[0], beside[1], beside[2]) << bit++
    }
  }
  const ao = AO_CORNERS[around]
  for (let i = 0; i < 4; i++) corners[i] = AO_LIGHT[(ao >> (i * 2)) & 3]
}

function meshTemplate(cell: number): void {
  const { solid, group, quads, first, count, pass } = palette
  const id = cells[cell]
  const x = (cell % P) - 1
  const z = (((cell / P) | 0) % P) - 1
  const y = ((cell / (P * P)) | 0) - 1
  const own = group[id]
  const buffer = passes[pass[id]]
  const end = (first[id] + count[id]) * Q_SIZE
  for (let q = first[id] * Q_SIZE; q < end; q += Q_SIZE) {
    const cull = quads[q + Q_CULL]
    if (cull >= 0) {
      const [nx, ny, nz] = FACE_NORMALS[cull]
      const neighbour = cells[cell + nx + (ny * P + nz) * P]
      if ((solid[neighbour] >> (cull ^ 1)) & 1 || (own !== 0 && group[neighbour] === own)) continue
    }
    const aoFace = quads[q + Q_AO_FACE]
    if (aoFace < 0) corners.fill(1)
    else faceCorners(aoFace, x, y, z, quads[q + Q_ON_FACE] === 1)
    emitTemplate(q, buffer, x, y, z)
  }
}

/** Copies one quad of a baked model to a cell, shaded by `corners`. */
function emitTemplate(q: number, buffer: QuadBuffer, x: number, y: number, z: number): void {
  const { quads } = palette
  const at = buffer.next()
  const { words } = buffer
  const tag = ((quads[q + Q_LAYER] << 16) | (NOT_CUBE_FACE << 29)) >>> 0
  const tint = quads[q + Q_TINT]
  const [u, v] = FACE_AXES[Math.max(quads[q + Q_AO_FACE], 0)]
  for (let i = 0; i < 4; i++) {
    const p = q + i * 3
    const s = Math.min(Math.max(quads[p + u] / UNITS, 0), 1)
    const t = Math.min(Math.max(quads[p + v] / UNITS, 0), 1)
    const near = corners[0] + (corners[1] - corners[0]) * s
    const far = corners[3] + (corners[2] - corners[3]) * s
    const light = Math.round(quads[q + Q_LIGHT] * (near + (far - near) * t))
    const to = at + i * 4
    const uv = q + 12 + i * 2
    words[to] = (quads[p] + x * UNITS + BIAS) | ((quads[p + 1] + y * UNITS + BIAS) << 16)
    words[to + 1] = (quads[p + 2] + z * UNITS + BIAS) | tag
    words[to + 2] = quads[uv] | (quads[uv + 1] << 16)
    words[to + 3] = (tint >> 16) | (tint & 0xff00) | ((tint & 0xff) << 16) | (light << 24)
  }
}

export interface Caps extends Mesh {
  /** World x and z of the region each vertex is measured from. */
  regions: Int32Array<ArrayBuffer>
}

/**
 * The faces a horizontal cut lays bare: the tops (or undersides) of the blocks in one layer that a neighbour
 * hides. Only that layer is read, so a cut through a whole ship is remade within a frame.
 */
export function meshCaps(
  sections: Sections,
  regions: number[],
  height: number,
  up: boolean,
  states: Palette,
  only: Sections | null = null,
): Caps {
  palette = states
  for (const pass of passes) pass.length = 0
  const { kind, cube, pass, first, count, quads } = palette
  const face = up ? 1 : 0
  const layer = height & (N - 1)
  const ends: number[][] = [[], [], []]
  corners.fill(1)
  for (const region of regions) {
    const [rx, , rz] = unpackKey(region)
    rowWords.fill(0)
    for (let part = 0; part < 4; part++) {
      const [px, pz] = [part & 1, part >> 1]
      const key = packKey(rx * 2 + px, height >> 4, rz * 2 + pz)
      const section = sections.get(key)
      const wanted = only?.get(key)
      if (section === undefined || (only !== null && wanted === undefined)) continue
      const start = (height & 15) << 8
      for (let i = 0; i < 256; i++) {
        const id = section[start + i]
        if (id === EMPTY || (wanted !== undefined && wanted[start + i] === 0)) continue
        const x = (i & 15) + px * 16
        const z = (i >> 4) + pz * 16
        if (kind[id] !== TEMPLATE) {
          rowWords[z] |= 1 << x
          keys[z * N + x] = cube[id * 6 + face] | (pass[id] << 24)
          continue
        }
        const end = (first[id] + count[id]) * Q_SIZE
        for (let q = first[id] * Q_SIZE; q < end; q += Q_SIZE) {
          if (quads[q + Q_CULL] === face) emitTemplate(q, passes[pass[id]], x, layer, z)
        }
      }
    }
    mergePlane(face, layer, rowWords, 0)
    passes.forEach((buffer, i) => ends[i].push(buffer.length / WORDS_PER_QUAD))
  }
  const mesh = collect()
  const origins = new Int32Array((mesh.data.length / WORDS_PER_QUAD) * 8)
  let vertex = 0
  for (const passEnds of ends) {
    regions.forEach((region, i) => {
      const [rx, , rz] = unpackKey(region)
      for (let n = (passEnds[i] - (passEnds[i - 1] ?? 0)) * 4; n > 0; n--) {
        origins[vertex++] = rx * N
        origins[vertex++] = rz * N
      }
    })
  }
  return { ...mesh, regions: origins }
}
