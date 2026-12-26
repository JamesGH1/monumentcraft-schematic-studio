import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Ray } from '../src/camera.ts'
import { pick } from '../src/pick.ts'
import type { Vec3 } from '../src/world.ts'
import { Blocks, SLAB, STONE, testPalette } from './helpers.ts'

const palette = testPalette()

function ray(origin: Vec3, target: Vec3): Ray {
  const arm = target.map((n, i) => n - origin[i])
  const length = Math.hypot(...arm)
  return { origin, direction: arm.map((n) => n / length) as Vec3 }
}

test('hits the near face of the first block, from every side and across zero', () => {
  const { sections } = new Blocks().set(-1, -1, -1, STONE)
  const middle: Vec3 = [-0.5, -0.5, -0.5]
  const from: Vec3[] = [[0, -9, 0], [0, 9, 0], [0, 0, -9], [0, 0, 9], [-9, 0, 0], [9, 0, 0]]
  from.forEach((offset, face) => {
    const hit = pick(ray(offset.map((n, i) => n + middle[i]) as Vec3, middle), sections, palette, 50)
    assert.equal(hit?.face, face)
    assert.deepEqual(hit?.cell, [-1, -1, -1])
    assert.ok(Math.abs(hit.distance - 8.5) < 1e-9)
  })
})

test('sees over a slab to what is behind it, and lands on its real top', () => {
  const { sections } = new Blocks().set(0, 0, 0, SLAB).set(0, 0, -1, STONE)
  assert.deepEqual(pick(ray([0.5, 0.75, 5], [0.5, 0.75, 0]), sections, palette, 50)?.cell, [0, 0, -1])
  const top = pick(ray([0.5, 5, 0.5], [0.5, 0, 0.5]), sections, palette, 50)
  assert.equal(top?.face, 1)
  assert.equal(top.point[1], 0.5)
})

test('skips layers that are cut away, and gives up at the limit', () => {
  const { sections } = new Blocks().fill([0, 0, 0], [0, 9, 0], STONE)
  const down = ray([0.5, 20, 0.5], [0.5, 0, 0.5])
  assert.deepEqual(pick(down, sections, palette, 50, { bottom: 0, top: 4 })?.cell, [0, 4, 0])
  assert.equal(pick(down, sections, palette, 5), null)
})

test('from inside solid blocks it finds what one sees: the first surface after leaving them', () => {
  const { sections } = new Blocks().fill([0, 0, 0], [3, 0, 0], STONE).set(9, 0, 0, STONE)
  const hit = pick(ray([1.5, 0.5, 0.5], [20, 0.5, 0.5]), sections, palette, 50)
  assert.deepEqual(hit?.cell, [9, 0, 0])
  assert.equal(hit.distance, 7.5)
  const down = pick(ray([1.5, 0.75, 0.5], [1.5, 0, 0.5]), new Blocks().set(1, 0, 0, SLAB).sections, palette, 50)
  assert.equal(down?.distance, 0.25, 'the empty half of a slab is not inside')
})
