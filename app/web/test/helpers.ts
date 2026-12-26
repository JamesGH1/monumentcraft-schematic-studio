import { type BakedModel, type BakedQuad, FACE_AXES, Palette, UNITS } from '../src/palette.ts'
import { BIAS, type Mesh, meshRegion } from '../src/mesher.ts'
import { gather, indexOf, PADDED, type Section, sectionOf, type Vec3 } from '../src/world.ts'

export const STONE = 1
export const GLASS = 2
export const SLAB = 3
export const WATER = 4
export const PLANKS = 5

/** An axis-aligned box as six quads, corners counter-clockwise from outside. Units: 1/16 block. */
export function boxQuads(low: Vec3, high: Vec3, layer: number): BakedQuad[] {
  return FACE_AXES.map(([u, v], face) => {
    const axis = 3 - u - v
    const corners = [[0, 0], [1, 0], [1, 1], [0, 1]].map(([a, b]) => {
      const p = [0, 0, 0]
      p[axis] = face & 1 ? high[axis] : low[axis]
      p[u] = a ? high[u] : low[u]
      p[v] = b ? high[v] : low[v]
      return p
    })
    if ([1, 2, 5].includes(face)) corners.reverse()
    const onFace = corners[0][axis] === (face & 1 ? 16 : 0)
    return [...corners.flat(), 0, 0, 16, 0, 16, 16, 0, 16, layer, onFace ? face : -1, face, 0xffffff]
  })
}

const cube = (layer: number, more: Partial<BakedModel> = {}): BakedModel => ({
  cube: Array(6).fill(layer),
  solid: 63,
  layer: 0,
  quads: [],
  group: 0,
  ...more,
})

export function testPalette(): Palette {
  const palette = new Palette()
  palette.define(STONE, cube(10))
  palette.define(GLASS, cube(20, { solid: 0, layer: 2, group: 1 }))
  palette.define(SLAB, { cube: null, solid: 1, layer: 0, group: 0, quads: boxQuads([0, 0, 0], [16, 8, 16], 30) })
  palette.define(WATER, cube(40, { solid: 0, layer: 2, group: 2, surface: boxQuads([0, 0, 0], [16, 14, 16], 40) }))
  palette.define(PLANKS, cube(50))
  return palette
}

export class Blocks {
  readonly sections = new Map<number, Section>()

  set(x: number, y: number, z: number, id: number): this {
    const key = sectionOf(x, y, z)
    let section = this.sections.get(key)
    if (section === undefined) this.sections.set(key, (section = new Uint16Array(4096)))
    section[indexOf(x, y, z)] = id
    return this
  }

  fill([x0, y0, z0]: Vec3, [x1, y1, z1]: Vec3, id: number): this {
    for (let y = y0; y <= y1; y++) for (let z = z0; z <= z1; z++) for (let x = x0; x <= x1; x++) this.set(x, y, z, id)
    return this
  }

  mesh(region: number, palette = testPalette()): Mesh {
    const cells = new Uint16Array(PADDED ** 3)
    gather(this.sections, region, cells)
    return meshRegion(cells, palette)
  }
}

export interface Quad {
  corners: Vec3[]
  uv: [number, number][]
  layer: number
  light: number[]
  normal: Vec3
  area: number
}

/** Reads packed quads back into blocks, the way the vertex shader does. */
export function decode({ data }: Mesh): Quad[] {
  const quads: Quad[] = []
  for (let q = 0; q < data.length; q += 16) {
    const corners: Vec3[] = []
    const uv: [number, number][] = []
    const light: number[] = []
    for (let i = 0; i < 4; i++) {
      const [a, b, c, d] = data.subarray(q + i * 4, q + i * 4 + 4)
      const at = (n: number) => (n - BIAS) / UNITS
      corners.push([at(a & 0xffff), at(a >>> 16), at(b & 0xffff)])
      uv.push([(c & 0x7fff) / 512, ((c >>> 16) & 0x7fff) / 512])
      light.push(d >>> 24)
    }
    const [p, r, s] = corners
    const e = [r[0] - p[0], r[1] - p[1], r[2] - p[2]]
    const f = [s[0] - r[0], s[1] - r[1], s[2] - r[2]]
    const cross: Vec3 = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]]
    const area = Math.hypot(...cross)
    const normal = cross.map((n) => Math.round(n / area) + 0) as Vec3
    quads.push({ corners, uv, layer: (data[q + 1] >>> 16) & 0x1fff, light, normal, area })
  }
  return quads
}
