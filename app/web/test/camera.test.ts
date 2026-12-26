import assert from 'node:assert/strict'
import { test } from 'node:test'
import { CameraRig, type Ray } from '../src/camera.ts'
import type { Box, Vec3 } from '../src/world.ts'

function rig(parallel: boolean): CameraRig {
  return Object.assign(new CameraRig(), { width: 1000, height: 700, parallel })
}

/** Distance from a point to a ray. */
function off({ origin, direction }: Ray, point: Vec3): number {
  const arm = point.map((n, i) => n - origin[i])
  const along = arm.reduce((sum, n, i) => sum + n * direction[i], 0)
  return Math.hypot(...arm.map((n, i) => n - direction[i] * along))
}

const under = (camera: CameraRig, x: number, y: number, distance: number): Vec3 => {
  const { origin, direction } = camera.ray(x, y)
  return origin.map((n, i) => n + direction[i] * distance) as Vec3
}

for (const parallel of [false, true]) {
  const kind = parallel ? 'parallel' : 'perspective'

  test(`${kind}: the point under the pointer stays there while turning and zooming`, () => {
    const camera = rig(parallel)
    const held = under(camera, 220, 510, 80)
    camera.orbit(0.8, -0.3, held)
    assert.ok(off(camera.ray(220, 510), held) < 1e-9)
    camera.zoom(0.6, 220, 510, 80)
    assert.ok(off(camera.ray(220, 510), held) < 1e-9)
  })

  test(`${kind}: a pan carries the point along with the pointer`, () => {
    const camera = rig(parallel)
    const held = under(camera, 500, 350, camera.reach)
    camera.pan(130, -45, held)
    assert.ok(off(camera.ray(630, 305), held) < 1e-6)
  })

  test(`${kind}: framing shows every corner of the box`, () => {
    const camera = rig(parallel)
    const box: Box = [-20, 0, 5, 500, 60, 40]
    Object.assign(camera, camera.framing(box, 0.7, -0.5))
    const { right, up, forward } = camera.basis
    for (const x of [-20, 501]) {
      for (const y of [0, 61]) {
        for (const z of [5, 41]) {
          const arm = [x, y, z].map((n, i) => n - camera.position[i])
          const [a, b, depth] = [right, up, forward].map((axis) => arm.reduce((sum, n, i) => sum + n * axis[i], 0))
          const half = parallel ? camera.halfHeight : depth * (camera.halfHeight / camera.reach)
          assert.ok(Math.abs(b) <= half && Math.abs(a) <= (half * 1000) / 700, `corner ${x} ${y} ${z}`)
        }
      }
    }
  })
}

test('framing uses the picture: two sides touch the margin, however the box lies', () => {
  for (const box of [[-20, 0, 5, 500, 60, 40], [0, 0, 0, 3, 90, 3], [-200, 0, -200, 200, 4, 200]] as Box[]) {
    const camera = rig(false)
    Object.assign(camera, camera.framing(box, -0.62, -0.42))
    const spots = [0, 3].flatMap((x) => [1, 4].flatMap((y) => [2, 5].map((z) => camera.project([box[x] + +(x > 2), box[y] + +(y > 2), box[z] + +(z > 2)])!)))
    const [xs, ys] = [spots.map(([x]) => x), spots.map(([, y]) => y)]
    const share = Math.max((Math.max(...xs) - Math.min(...xs)) / 1000, (Math.max(...ys) - Math.min(...ys)) / 700)
    assert.ok(share > 0.87 && share < 0.89, `fills ${share}`)
    assert.ok(Math.abs(Math.max(...xs) + Math.min(...xs) - 1000) < 1 && Math.abs(Math.max(...ys) + Math.min(...ys) - 700) < 1, 'centred')
  }
})

test('framing keeps clear of what lies over the top of the picture', () => {
  const camera = rig(false)
  camera.covered = 200
  Object.assign(camera, camera.framing([0, 0, 0, 5, 90, 5], -0.62, -0.1))
  const tops = [0, 6].flatMap((x) => [0, 6].map((z) => camera.project([x, 91, z])![1]))
  assert.ok(Math.min(...tops) > 200 && Math.min(...tops) < 260, String(tops))
})

test('never turns over', () => {
  const camera = rig(false)
  camera.orbit(0, 100, [0, 0, 0])
  assert.equal(camera.pitch, Math.PI / 2)
  assert.ok(camera.basis.up.every(Number.isFinite))
})

test('knows whether a box is in the picture, from afar, from close by and behind it', () => {
  const camera = rig(false)
  Object.assign(camera, camera.framing([0, 0, 0, 99, 20, 99], -0.62, -0.42))
  assert.ok(camera.sees([0, 0, 0, 99, 20, 99]) && camera.sees([40, 0, 40, 41, 3, 41]))
  assert.ok(!camera.sees([400, 0, 0, 420, 10, 20]), 'beside the picture')
  const { position } = camera
  const behind = position.map((n, i) => Math.round(n - 40 * camera.basis.forward[i]))
  assert.ok(!camera.sees([...behind, ...behind.map((n) => n + 5)] as Box), 'behind us')
  Object.assign(camera, { position: [50, 30, 60], yaw: 0, pitch: -1.2 })
  assert.ok(camera.sees([-500, 0, -500, 500, 20, 500]), 'we stand so close that most of it is outside')
})
