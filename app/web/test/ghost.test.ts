import assert from 'node:assert/strict'
import { test } from 'node:test'
import { Matrix4, Object3D, Vector3 } from 'three'
import { type Turn, turnedSize, turnShift } from '../src/ghost.ts'
import type { Vec3 } from '../src/world.ts'

test('a turned and mirrored ghost fills exactly the box the server will copy to', () => {
  const size: Vec3 = [5, 3, 2]
  for (const rotate of [0, 90, 180, 270] as const) {
    for (const mirror of [null, 'x', 'z'] as const) {
      const turn: Turn = { rotate, mirror }
      const ghost = new Object3D()
      const [dx, dz] = turnShift(size, turn)
      ghost.position.set(dx, 0, dz)
      ghost.rotation.y = (-rotate * Math.PI) / 180
      ghost.scale.set(mirror === 'x' ? -1 : 1, 1, mirror === 'z' ? -1 : 1)
      ghost.updateMatrix()
      const corners = [new Vector3(0, 0, 0), new Vector3(...size)].map((c) => c.applyMatrix4(new Matrix4().copy(ghost.matrix)))
      const low = corners[0].clone().min(corners[1]).toArray().map(Math.round)
      const high = corners[0].clone().max(corners[1]).toArray().map(Math.round)
      assert.deepEqual(low.map((n) => n + 0), [0, 0, 0])
      assert.deepEqual(high, turnedSize(size, turn))
    }
  }
  // Clockwise seen from above: what lay to the east (+x) lies to the south (+z).
  const turned = new Vector3(1, 0, 0).applyAxisAngle(new Vector3(0, 1, 0), -Math.PI / 2)
  assert.deepEqual(turned.toArray().map((n) => Math.round(n) + 0), [0, 0, 1])
})
