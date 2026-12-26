/** Edits worked out on the page itself, so that they are drawn before the server has answered. */

import { type Patch, patchSection } from '../doc.ts'
import { type Box, indexOf, packKey, SECTION, sectionOf, type Sections, type Vec3 } from '../world.ts'

export type Where = 'all' | 'air' | 'solid' | 'walls' | 'shell'

export function patchCells(cells: Iterable<{ cell: Vec3; id: number }>): Patch {
  const patch: Patch = new Map()
  for (const { cell, id } of cells) patchSection(patch, sectionOf(...cell))[indexOf(...cell)] = id
  return patch
}

/** The same cells as sections of their own. */
export function sectionsOf(cells: Iterable<{ cell: Vec3; id: number }>): Map<number, Uint16Array> {
  const out = new Map<number, Uint16Array>()
  for (const { cell, id } of cells) {
    const key = sectionOf(...cell)
    let section = out.get(key)
    if (section === undefined) out.set(key, (section = new Uint16Array(SECTION ** 3)))
    section[indexOf(...cell)] = id
  }
  return out
}

/** Calls back for each stretch along x of a box: its section, first index in it, length, and world y and z. */
export function eachRow(
  [x0, y0, z0, x1, y1, z1]: Box,
  visit: (key: number, start: number, length: number, x: number, y: number, z: number) => void,
): void {
  for (let sy = y0 >> 4; sy <= y1 >> 4; sy++)
    for (let sz = z0 >> 4; sz <= z1 >> 4; sz++)
      for (let sx = x0 >> 4; sx <= x1 >> 4; sx++) {
        const key = packKey(sx, sy, sz)
        const [from, to] = [Math.max(x0, sx * SECTION), Math.min(x1, sx * SECTION + SECTION - 1)]
        for (let y = Math.max(y0, sy * SECTION); y <= Math.min(y1, sy * SECTION + SECTION - 1); y++)
          for (let z = Math.max(z0, sz * SECTION); z <= Math.min(z1, sz * SECTION + SECTION - 1); z++)
            visit(key, indexOf(from, y, z), to - from + 1, from, y, z)
      }
}

export function patchBox(box: Box, id: number, where: Where, blocks: Sections): Patch {
  const patch: Patch = new Map()
  const [x0, y0, z0, x1, y1, z1] = box
  eachRow(box, (key, start, length, x, y, z) => {
    const section = blocks.get(key)
    const cells = patchSection(patch, key)
    const onSide = z === z0 || z === z1 || (where === 'shell' && (y === y0 || y === y1))
    for (let i = 0; i < length; i++) {
      const filled = section !== undefined && section[start + i] !== 0
      const wanted =
        where === 'all' ||
        (where === 'air' && !filled) ||
        (where === 'solid' && filled) ||
        ((where === 'walls' || where === 'shell') && (onSide || x + i === x0 || x + i === x1))
      if (wanted) cells[start + i] = id
    }
  })
  return patch
}

/** How many blocks of each state id a box holds. */
export function countIn(box: Box, blocks: Sections): Map<number, number> {
  const counts = new Map<number, number>()
  eachRow(box, (key, start, length) => {
    const section = blocks.get(key)
    if (section === undefined) return
    let id = 0
    let run = 0
    for (let i = start; i < start + length; i++) {
      if (section[i] === id) {
        run++
        continue
      }
      if (id !== 0) counts.set(id, (counts.get(id) ?? 0) + run)
      id = section[i]
      run = 1
    }
    if (id !== 0) counts.set(id, (counts.get(id) ?? 0) + run)
  })
  return counts
}

/** Do two sets of blocks hold the same in this box? */
export function sameIn(box: Box, a: Sections, b: Sections): boolean {
  let same = true
  eachRow(box, (key, start, length) => {
    const [one, other] = [a.get(key), b.get(key)]
    if (!same || one === other) return
    for (let i = start; i < start + length; i++) if ((one?.[i] ?? 0) !== (other?.[i] ?? 0)) same = false
  })
  return same
}

/** The blocks of a box on their own, moved so that its lowest corner is at 0 0 0. */
export function cutOut(box: Box, blocks: Sections): Map<number, Uint16Array> {
  const out = new Map<number, Uint16Array>()
  eachRow(box, (key, start, length, x, y, z) => {
    const section = blocks.get(key)
    if (section === undefined) return
    for (let i = 0; i < length; i++) {
      const id = section[start + i]
      if (id === 0) continue
      const [tx, ty, tz] = [x + i - box[0], y - box[1], z - box[2]]
      const to = sectionOf(tx, ty, tz)
      let target = out.get(to)
      if (target === undefined) out.set(to, (target = new Uint16Array(SECTION ** 3)))
      target[indexOf(tx, ty, tz)] = id
    }
  })
  return out
}

export function boxBetween(a: Vec3, b: Vec3): Box {
  const low = a.map((n, i) => Math.min(n, b[i]))
  const high = a.map((n, i) => Math.max(n, b[i]))
  return [...low, ...high] as Box
}

export const sizeOf = (box: Box): Vec3 => [box[3] - box[0] + 1, box[4] - box[1] + 1, box[5] - box[2] + 1]
export const volumeOf = (box: Box): number => sizeOf(box).reduce((a, b) => a * b)
