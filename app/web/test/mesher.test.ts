import assert from 'node:assert/strict'
import { test } from 'node:test'
import { FACE_NORMALS } from '../src/palette.ts'
import { meshCaps } from '../src/mesher.ts'
import { packKey } from '../src/world.ts'
import { Blocks, decode, GLASS, PLANKS, SLAB, STONE, testPalette, WATER } from './helpers.ts'

const ORIGIN = packKey(0, 0, 0)

test('one block is six outward quads with upright textures', () => {
  const quads = decode(new Blocks().set(5, 6, 7, STONE).mesh(ORIGIN))
  assert.deepEqual(
    quads.map((q) => q.normal),
    FACE_NORMALS.map((n) => [...n]),
  )
  assert.ok(quads.every((q) => q.area === 1 && q.layer === 10))
  for (const q of quads.slice(2))
    q.corners.forEach(([, y], i) => assert.equal(q.uv[i][1], 7 - y, 'the top of a side shows the top of its texture'))
  const south = quads[3]
  south.corners.forEach(([x], i) => assert.equal(south.uv[i][0], x - 5))
  const north = quads[2]
  north.corners.forEach(([x], i) => assert.equal(north.uv[i][0], 6 - x))
})

test('a full region merges to six quads, and a surrounded one to none', () => {
  const alone = new Blocks().fill([0, 0, 0], [31, 31, 31], STONE)
  assert.deepEqual(alone.mesh(ORIGIN).counts, [6, 0, 0])
  const inside = new Blocks().fill([-1, -1, -1], [32, 32, 32], STONE)
  assert.deepEqual(inside.mesh(ORIGIN).counts, [0, 0, 0])
})

test('different textures are not merged', () => {
  const blocks = new Blocks().fill([0, 0, 0], [3, 0, 0], STONE).set(4, 0, 0, PLANKS)
  assert.equal(blocks.mesh(ORIGIN).counts[0], 4 * 2 + 2)
})

test('faces between regions are hidden, at positive and negative coordinates', () => {
  for (const [a, b, left, right] of [
    [31, 32, 0, 1],
    [-33, -32, -2, -1],
  ]) {
    const blocks = new Blocks().set(a, 3, 3, STONE).set(b, 3, 3, STONE)
    const quads = [left, right].map((x) => decode(blocks.mesh(packKey(x, 0, 0))))
    assert.deepEqual(quads.map((q) => q.length), [5, 5])
    assert.ok(!quads[0].some((q) => q.normal[0] === 1) && !quads[1].some((q) => q.normal[0] === -1))
  }
})

test('every visible face is covered exactly once in a random build', () => {
  const blocks = new Blocks()
  let seed = 7
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647
  const solid = new Set<string>()
  for (let y = -1; y <= 32; y++)
    for (let z = -1; z <= 32; z++)
      for (let x = -1; x <= 32; x++)
        if (random() < 0.4) {
          blocks.set(x, y, z, random() < 0.5 ? STONE : PLANKS)
          solid.add(`${x} ${y} ${z}`)
        }
  let faces = 0
  for (const cell of solid) {
    const [x, y, z] = cell.split(' ').map(Number)
    if (Math.min(x, y, z) < 0 || Math.max(x, y, z) > 31) continue
    for (const [dx, dy, dz] of FACE_NORMALS) if (!solid.has(`${x + dx} ${y + dy} ${z + dz}`)) faces++
  }
  const area = decode(blocks.mesh(ORIGIN)).reduce((sum, q) => sum + q.area, 0)
  assert.equal(area, faces)
})

test('glass hides its own kind only, and goes in the translucent pass', () => {
  const pair = new Blocks().set(0, 0, 0, GLASS).set(1, 0, 0, GLASS)
  assert.deepEqual(pair.mesh(ORIGIN).counts, [0, 0, 6])
  const mixed = new Blocks().set(0, 0, 0, GLASS).set(1, 0, 0, STONE)
  assert.deepEqual(mixed.mesh(ORIGIN).counts, [6, 0, 5])
})

test('a slab hides what lies under it, not what stands beside it', () => {
  const below = new Blocks().set(0, 0, 0, STONE).set(0, 1, 0, SLAB)
  assert.deepEqual(below.mesh(ORIGIN).counts, [5 + 5, 0, 0])
  const across = new Blocks().set(31, 0, 0, STONE).set(32, 0, 0, SLAB)
  assert.deepEqual(across.mesh(ORIGIN).counts, [6, 0, 0])
  assert.deepEqual(across.mesh(packKey(1, 0, 0)).counts, [5, 0, 0])
})

test('water is lowered only at its surface', () => {
  const quads = decode(new Blocks().fill([0, 0, 0], [0, 2, 0], WATER).mesh(ORIGIN))
  const tops = quads.flatMap((q) => q.corners.map((c) => c[1]))
  assert.equal(Math.max(...tops), 2 + 14 / 16)
  assert.equal(quads.filter((q) => q.normal[1] === 1).length, 1)
})

test('corner shadows: dark next to a wall, and never stretched wrongly by merging', () => {
  const floor = new Blocks().fill([0, 0, 0], [7, 0, 7], STONE)
  assert.equal(floor.mesh(ORIGIN).counts[0], 6)
  floor.fill([0, 1, 0], [7, 1, 0], STONE)
  const tops = decode(floor.mesh(ORIGIN)).filter((q) => q.normal[1] === 1 && q.corners[0][1] === 1)
  // The row beside the wall is one long quad: its ends have the same shadows. The rest merges into another.
  assert.equal(tops.length, 4)
  const shaded = tops.filter((q) => new Set(q.light).size > 1)
  for (const q of shaded)
    q.corners.forEach(([, , z], i) => assert.equal(q.light[i] < 255, z === 1, 'only the wall side is dark'))
  assert.equal(tops.reduce((sum, q) => sum + q.area, 0), 56)
})

test('shadows cross region borders', () => {
  const blocks = new Blocks().set(31, 0, 5, STONE).set(32, 1, 5, STONE)
  const top = decode(blocks.mesh(ORIGIN)).find((q) => q.normal[1] === 1)
  assert.ok(top)
  top.corners.forEach(([x], i) => assert.equal(top.light[i] < 255, x === 32))
})

test('a cut lays bare the hidden tops of one layer, unshaded, and nothing else', () => {
  const blocks = new Blocks().fill([0, 0, 0], [63, 63, 31], STONE).fill([4, 4, 4], [8, 8, 8], PLANKS)
  blocks.set(20, 6, 20, SLAB)
  const caps = (height: number) => meshCaps(blocks.sections, [ORIGIN, packKey(1, 0, 0)], height, true, testPalette())
  const cut = caps(6)
  const quads = decode(cut)
  assert.ok(quads.every((q) => q.normal[1] === 1 && q.light.every((l) => l === 255)))
  assert.ok(quads.every((q) => q.corners.every((c) => c[1] === 7)))
  assert.equal(quads.filter((q) => q.layer === 50).length, 1)
  // The slab's top is inside its cell and never hidden, so it is not a cap.
  assert.equal(quads.reduce((sum, q) => sum + q.area, 0), 64 * 32 - 1)
  assert.equal(cut.regions.length, quads.length * 8)
  assert.deepEqual([cut.regions[0], cut.regions.at(-2)], [0, 32])
  assert.equal(caps(31).counts[0], 2)
})
