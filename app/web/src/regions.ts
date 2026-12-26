/** Draws a set of sections as one mesh per 32x32x32 region, and cuts it horizontally. */

import {
  BufferAttribute,
  BufferGeometry,
  type Material,
  Group,
  Mesh as SceneMesh,
  Sphere,
  Vector3,
  type Vector2,
  type Vector4,
} from 'three'
import { type Mesh, meshCaps, meshRegion, WORDS_PER_QUAD } from './mesher.ts'
import type { Palette } from './palette.ts'
import type { PickRange } from './pick.ts'
import type { MeshTarget } from './pool.ts'
import { gather, heightOf, packKey, PADDED, REGION, type Sections, unpackKey } from './world.ts'

/** Materials for the opaque, cutout and translucent quads. */
export type Passes = [Material, Material, Material]

export interface Look {
  whole: Passes
  /** For regions a cut runs through. */
  cut: Passes
  /** For the faces a cut lays bare. */
  caps: Passes
  /** What all of them mix the blocks' colours towards: red, green, blue, amount. */
  wash: Vector4
  /** 1 to take the blocks' own colours away first; 1 to draw stripes. */
  manner: Vector2
}

export const UNCUT: PickRange = { bottom: -Infinity, top: Infinity }

let sharedIndex = new BufferAttribute(new Uint32Array(0), 1)

/** Two triangles per quad. The same numbers for every mesh, so all share one buffer; it grows when needed. */
function indexFor(quads: number): BufferAttribute {
  if (sharedIndex.count < quads * 6) {
    const size = Math.max(8192, 2 ** Math.ceil(Math.log2(quads)))
    const index = new Uint32Array(size * 6)
    for (let q = 0, i = 0; q < size; q++) {
      const v = q * 4
      index[i++] = v
      index[i++] = v + 1
      index[i++] = v + 2
      index[i++] = v + 2
      index[i++] = v + 3
      index[i++] = v
    }
    sharedIndex = new BufferAttribute(index, 1)
  }
  return sharedIndex
}

function freeOnUpload(this: BufferAttribute): void {
  this.array = new Uint32Array(0)
}

export function toGeometry({ data, counts }: Mesh): BufferGeometry {
  const geometry = new BufferGeometry()
  const attribute = new BufferAttribute(data, 4)
  attribute.onUpload(freeOnUpload)
  geometry.setAttribute('data', attribute)
  geometry.setIndex(indexFor(data.length / WORDS_PER_QUAD))
  let start = 0
  counts.forEach((quads, pass) => {
    if (quads > 0) geometry.addGroup(start * 6, quads * 6, pass)
    start += quads
  })
  return geometry
}

export function disposeGeometry(geometry: BufferGeometry): void {
  // The index belongs to everyone: taken off first, it isn't deleted along with this geometry.
  geometry.setIndex(null)
  geometry.dispose()
}

const REGION_SPHERE = new Sphere(new Vector3(16, 16, 16), Math.hypot(18, 18, 18))
const scratch = new Uint16Array(PADDED ** 3)

export class RegionLayer implements MeshTarget {
  readonly group = new Group()
  readonly #meshes = new Map<number, SceneMesh<BufferGeometry, Passes>>()
  readonly #palette: Palette
  readonly #look: Look
  readonly #caps: SceneMesh<BufferGeometry, Passes>[] = []
  /** What to draw. After replacing or changing it, say which regions to draw again. */
  sections: Sections
  /** Draw just the cells filled in here; the others only hide what is behind them. */
  only: Sections | null = null
  #range = UNCUT

  constructor(palette: Palette, look: Look, sections: Sections) {
    this.#palette = palette
    this.#look = look
    this.sections = sections
  }

  read(region: number, out: Uint16Array): boolean {
    return gather(this.sections, region, out)
  }

  readOnly(region: number): Uint16Array<ArrayBuffer> | null {
    if (this.only === null) return null
    const out = new Uint16Array(PADDED ** 3)
    gather(this.only, region, out)
    return out
  }

  /** Meshes one region here and now: about a third of a millisecond. */
  drawNow(region: number): void {
    this.show(region, this.read(region, scratch) ? meshRegion(scratch, this.#palette, this.readOnly(region)) : null)
  }

  show(region: number, mesh: Mesh | null): void {
    const old = this.#meshes.get(region)
    if (old) disposeGeometry(old.geometry)
    if (mesh === null || mesh.data.length === 0) {
      if (old) this.group.remove(old)
      this.#meshes.delete(region)
      return
    }
    const geometry = toGeometry(mesh)
    geometry.boundingSphere = REGION_SPHERE
    if (old) {
      old.geometry = geometry
      return
    }
    const object = new SceneMesh(geometry, this.#look.whole)
    const [x, y, z] = unpackKey(region)
    object.position.set(x * REGION, y * REGION, z * REGION)
    object.updateMatrix()
    object.matrixAutoUpdate = false
    object.matrixWorldNeedsUpdate = true
    this.#cutMesh(object, y)
    this.#meshes.set(region, object)
    this.group.add(object)
  }

  /** Show only the layers of a range of world heights. */
  cut(range: PickRange): void {
    this.#range = range
    for (const [region, mesh] of this.#meshes) this.#cutMesh(mesh, unpackKey(region)[1])
    this.drawCaps()
  }

  #cutMesh(mesh: SceneMesh<BufferGeometry, Passes>, ry: number): void {
    const { bottom, top } = this.#range
    const [low, high] = [ry * REGION, ry * REGION + REGION - 1]
    mesh.visible = low <= top && high >= bottom
    mesh.material = top <= high || bottom >= low ? this.#look.cut : this.#look.whole
  }

  /** Redo the cut faces after the cut or the blocks beside it changed. */
  drawCaps(): void {
    for (const mesh of this.#caps) {
      disposeGeometry(mesh.geometry)
      this.group.remove(mesh)
    }
    this.#caps.length = 0
    const { bottom, top } = this.#range
    if (top !== Infinity) this.#addCaps(top, true)
    if (bottom !== -Infinity) this.#addCaps(bottom, false)
  }

  #addCaps(height: number, up: boolean): void {
    const regions = new Set<number>()
    for (const key of this.sections.keys()) {
      if (heightOf(key) !== height >> 4) continue
      const [x, y, z] = unpackKey(key)
      regions.add(packKey(x >> 1, y >> 1, z >> 1))
    }
    const caps = meshCaps(this.sections, [...regions], height, up, this.#palette, this.only)
    if (caps.data.length === 0) return
    const geometry = toGeometry(caps)
    geometry.setAttribute('region', new BufferAttribute(caps.regions, 2))
    const mesh = new SceneMesh(geometry, this.#look.caps)
    mesh.frustumCulled = false
    mesh.position.y = (height >> 5) * REGION
    this.#caps.push(mesh)
    this.group.add(mesh)
  }

  /** Take away the pictures of all other regions; these stay until their new ones come. */
  keep(regions: ReadonlySet<number>): void {
    for (const region of [...this.#meshes.keys()]) if (!regions.has(region)) this.show(region, null)
  }

  clear(): void {
    for (const { geometry } of [...this.#meshes.values(), ...this.#caps]) disposeGeometry(geometry)
    this.#meshes.clear()
    this.#caps.length = 0
    this.group.clear()
  }
}
