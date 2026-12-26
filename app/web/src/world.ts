/** Blocks as 16x16x16 sections of state ids, and the 32x32x32 regions they are drawn in. Id 0 is empty. */

export const SECTION = 16
export const REGION = 32
export const PADDED = REGION + 2

/** Read-only once stored: an edit stores a changed copy, so a section can be shared by several maps. */
export type Section = Uint16Array

export type Vec3 = [number, number, number]
/** Inclusive: x0 y0 z0 x1 y1 z1. */
export type Box = [number, number, number, number, number, number]

/** The smallest box around both. */
export function around(a: Box | null, b: Box | null): Box | null {
  if (a === null || b === null) return a ?? b
  return [0, 1, 2, 3, 4, 5].map((i) => (i < 3 ? Math.min : Math.max)(a[i], b[i])) as Box
}

const XZ = 65536
const HALF = XZ / 2

/** One number for a triple of section or region coordinates. */
export const packKey = (x: number, y: number, z: number): number => ((y + HALF) * XZ + z + HALF) * XZ + x + HALF

export function unpackKey(key: number): Vec3 {
  const x = key % XZ
  const rest = (key - x) / XZ
  const z = rest % XZ
  return [x - HALF, (rest - z) / XZ - HALF, z - HALF]
}

/** The y of a packed key, for looking through thousands of them. */
export const heightOf = (key: number): number => Math.floor(key / (XZ * XZ)) - HALF

export const sectionOf = (x: number, y: number, z: number): number => packKey(x >> 4, y >> 4, z >> 4)
export const indexOf = (x: number, y: number, z: number): number => ((y & 15) << 8) | ((z & 15) << 4) | (x & 15)

export type Sections = ReadonlyMap<number, Section>

export function blockAt(sections: Sections, x: number, y: number, z: number): number {
  const section = sections.get(sectionOf(x, y, z))
  return section === undefined ? 0 : section[indexOf(x, y, z)]
}

export function isEmpty(section: Section): boolean {
  for (let i = 0; i < section.length; i++) if (section[i] !== 0) return false
  return true
}

/**
 * The regions whose picture can change when the blocks in this box do: its own and those it borders. Those it
 * only meets at an edge or a corner get other shadows at most, and go into `shaded` when that is given.
 */
export function regionsTouching([x0, y0, z0, x1, y1, z1]: Box, into: Set<number>, shaded = into): void {
  const beside = (r: number, low: number, high: number) => (r < low >> 5 || r > high >> 5 ? 1 : 0)
  for (let ry = (y0 - 1) >> 5; ry <= (y1 + 1) >> 5; ry++)
    for (let rz = (z0 - 1) >> 5; rz <= (z1 + 1) >> 5; rz++)
      for (let rx = (x0 - 1) >> 5; rx <= (x1 + 1) >> 5; rx++) {
        const away = beside(rx, x0, x1) + beside(ry, y0, y1) + beside(rz, z0, z1)
        ;(away > 1 ? shaded : into).add(packKey(rx, ry, rz))
      }
}

const NOTHING: Section = new Uint16Array(4096)

/** The box of cells in which two versions of a section differ, or null. */
export function differenceBox(key: number, before: Section = NOTHING, after: Section = NOTHING): Box | null {
  if (before === after) return null
  let [x0, y0, z0, x1, y1, z1] = [16, 16, 16, -1, -1, -1]
  for (let i = 0; i < 4096; i++) {
    if (before[i] === after[i]) continue
    const [x, y, z] = [i & 15, i >> 8, (i >> 4) & 15]
    if (x < x0) x0 = x
    if (x > x1) x1 = x
    if (z < z0) z0 = z
    if (z > z1) z1 = z
    if (y < y0) y0 = y
    y1 = y
  }
  if (x1 < 0) return null
  const [bx, by, bz] = unpackKey(key).map((n) => n * SECTION)
  return [bx + x0, by + y0, bz + z0, bx + x1, by + y1, bz + z1]
}

// How the four sections along one axis of a padded region fall into it: first cell in the section, count, target.
const SPANS = [
  { from: 15, count: 1, to: 0 },
  { from: 0, count: 16, to: 1 },
  { from: 0, count: 16, to: 17 },
  { from: 0, count: 1, to: 33 },
] as const

/**
 * Copy a region and one cell around it into `out` (34x34x34, x fastest, then z, then y).
 * Returns false if the region itself is empty.
 */
export function gather(sections: Sections, region: number, out: Uint16Array): boolean {
  const [rx, ry, rz] = unpackKey(region)
  let found = false
  out.fill(0)
  for (let sy = 0; sy < 4; sy++) {
    const ySpan = SPANS[sy]
    for (let sz = 0; sz < 4; sz++) {
      const zSpan = SPANS[sz]
      for (let sx = 0; sx < 4; sx++) {
        const section = sections.get(packKey(rx * 2 + sx - 1, ry * 2 + sy - 1, rz * 2 + sz - 1))
        if (section === undefined) continue
        if ((sy === 1 || sy === 2) && (sz === 1 || sz === 2) && (sx === 1 || sx === 2)) found = true
        const xSpan = SPANS[sx]
        for (let y = 0; y < ySpan.count; y++) {
          for (let z = 0; z < zSpan.count; z++) {
            let from = ((ySpan.from + y) << 8) | ((zSpan.from + z) << 4) | xSpan.from
            let to = ((ySpan.to + y) * PADDED + zSpan.to + z) * PADDED + xSpan.to
            for (let n = xSpan.count; n > 0; n--) out[to++] = section[from++]
          }
        }
      }
    }
  }
  return found
}

/** The smallest inclusive box holding every block, or null when there are none. */
export function boundsOf(sections: Sections): Box | null {
  const box: Box = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity]
  for (const [key, section] of sections) {
    const [sx, sy, sz] = unpackKey(key)
    const [x0, y0, z0] = [sx * 16, sy * 16, sz * 16]
    const inside =
      x0 >= box[0] && y0 >= box[1] && z0 >= box[2] && x0 + 15 <= box[3] && y0 + 15 <= box[4] && z0 + 15 <= box[5]
    if (inside) continue
    for (let i = 0; i < section.length; i++) {
      if (section[i] === 0) continue
      const x = x0 + (i & 15)
      const y = y0 + (i >> 8)
      const z = z0 + ((i >> 4) & 15)
      if (x < box[0]) box[0] = x
      if (y < box[1]) box[1] = y
      if (z < box[2]) box[2] = z
      if (x > box[3]) box[3] = x
      if (y > box[4]) box[4] = y
      if (z > box[5]) box[5] = z
    }
  }
  return box[0] === Infinity ? null : box
}
