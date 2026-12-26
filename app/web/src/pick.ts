/** Finds the block under a ray by walking the grid cell by cell (Amanatides & Woo), then its exact shape. */

import type { Ray } from './camera.ts'
import { CUBE, EMPTY, LIQUID, type Palette, Q_SIZE, UNITS } from './palette.ts'
import { indexOf, type Section, sectionOf, type Sections, type Vec3 } from './world.ts'

export interface Hit {
  cell: Vec3
  id: number
  /** The side that was hit, in the usual face order. */
  face: number
  /** Where, in world blocks. */
  point: Vec3
  distance: number
}

export interface PickRange {
  bottom: number
  top: number
}

const ANYWHERE: PickRange = { bottom: -Infinity, top: Infinity }

/**
 * The first block whose surface the ray meets. A ray that starts inside solid blocks meets nothing until it has
 * left them: their faces look away from it, so they aren't on the screen either.
 */
export function pick(ray: Ray, sections: Sections, palette: Palette, limit: number, range = ANYWHERE): Hit | null {
  const { origin, direction } = ray
  const cell = origin.map(Math.floor) as Vec3
  const step = direction.map(Math.sign)
  const perCell = direction.map((d) => (d === 0 ? Infinity : Math.abs(1 / d)))
  const next = direction.map((d, i) =>
    d === 0 ? Infinity : (d > 0 ? cell[i] + 1 - origin[i] : origin[i] - cell[i]) * perCell[i],
  )
  let travelled = 0
  let axis = 1
  let sectionKey = NaN
  let section: Section | undefined
  let buried = true
  while (travelled <= limit) {
    if (cell[1] >= range.bottom && cell[1] <= range.top) {
      const key = sectionOf(cell[0], cell[1], cell[2])
      if (key !== sectionKey) {
        sectionKey = key
        section = sections.get(key)
      }
      const id = section === undefined ? EMPTY : section[indexOf(cell[0], cell[1], cell[2])]
      buried &&= id !== EMPTY && (palette.kind[id] === CUBE || palette.kind[id] === LIQUID)
      if (id !== EMPTY && !buried) {
        const hit = hitBlock(ray, cell, id, palette, travelled, axis * 2 + (step[axis] > 0 ? 0 : 1))
        if (hit) return hit
      }
    } else buried = false
    axis = next[0] < next[1] ? (next[0] < next[2] ? 0 : 2) : next[1] < next[2] ? 1 : 2
    travelled = next[axis]
    next[axis] += perCell[axis]
    cell[axis] += step[axis]
  }
  return null
}

// Axis * 2 + side (x- x+ y- y+ z- z+) to the usual face order.
const FACE_OF_AXIS = [4, 5, 0, 1, 2, 3]

function hitBlock(ray: Ray, at: Vec3, id: number, palette: Palette, entered: number, side: number): Hit | null {
  const cell: Vec3 = [...at]
  const along = (t: number) => ray.origin.map((o, i) => o + ray.direction[i] * t) as Vec3
  const count = palette.count[id]
  if (palette.kind[id] === CUBE || palette.kind[id] === LIQUID || count === 0) {
    return { cell, id, face: FACE_OF_AXIS[side], point: along(entered), distance: entered }
  }
  let nearest = Infinity
  let face = 1
  for (let q = palette.first[id]; q < palette.first[id] + count; q++) {
    const t = hitQuad(ray, cell, palette.quads, q * Q_SIZE)
    if (t >= 0 && t < nearest) {
      nearest = t
      face = quadFace(palette.quads, q * Q_SIZE, ray.direction)
    }
  }
  return nearest === Infinity ? null : { cell, id, face, point: along(nearest), distance: nearest }
}

/** Distance along the ray to a flat quad (taken as the parallelogram of its first three corners), or -1. */
function hitQuad({ origin, direction: d }: Ray, cell: Vec3, quads: Int32Array, q: number): number {
  const corner = (i: number, axis: number) => quads[q + i * 3 + axis] / UNITS
  const [ax, ay, az] = [corner(1, 0) - corner(0, 0), corner(1, 1) - corner(0, 1), corner(1, 2) - corner(0, 2)]
  const [bx, by, bz] = [corner(3, 0) - corner(0, 0), corner(3, 1) - corner(0, 1), corner(3, 2) - corner(0, 2)]
  const [px, py, pz] = [d[1] * bz - d[2] * by, d[2] * bx - d[0] * bz, d[0] * by - d[1] * bx]
  const area = ax * px + ay * py + az * pz
  if (Math.abs(area) < 1e-9) return -1
  const sx = origin[0] - cell[0] - corner(0, 0)
  const sy = origin[1] - cell[1] - corner(0, 1)
  const sz = origin[2] - cell[2] - corner(0, 2)
  const u = (sx * px + sy * py + sz * pz) / area
  if (u < 0 || u > 1) return -1
  const [qx, qy, qz] = [sy * az - sz * ay, sz * ax - sx * az, sx * ay - sy * ax]
  const v = (d[0] * qx + d[1] * qy + d[2] * qz) / area
  if (v < 0 || v > 1) return -1
  return (bx * qx + by * qy + bz * qz) / area
}

/** The main direction of the side of a quad that faces the ray. */
function quadFace(quads: Int32Array, q: number, direction: Vec3): number {
  const at = (i: number) => quads.subarray(q + i * 3, q + i * 3 + 3)
  const [a, b, d] = [at(0), at(1), at(3)]
  const e = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
  const f = [d[0] - a[0], d[1] - a[1], d[2] - a[2]]
  const normal = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]]
  const size = normal.map(Math.abs)
  const axis = size[1] >= size[0] && size[1] >= size[2] ? 1 : size[0] >= size[2] ? 0 : 2
  const towardsUs = normal[0] * direction[0] + normal[1] * direction[1] + normal[2] * direction[2] < 0
  return FACE_OF_AXIS[axis * 2 + (normal[axis] > 0 === towardsUs ? 1 : 0)]
}
