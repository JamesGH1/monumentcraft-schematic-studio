import assert from 'node:assert/strict'
import { test } from 'node:test'
import { CameraRig } from '../src/camera.ts'
import { type Wheel, WheelReader } from '../src/wheel.ts'
import { Zoom } from '../src/zoom.ts'

const NOTCH = 0.22
const FARTHEST = 2000

/** Looks north (-z) down a street of walls, one block thick, at these depths. */
function street(walls: number[], parallel = false) {
  const rig = Object.assign(new CameraRig(), { width: 1000, height: 700, position: [0.5, 0.5, 0], yaw: 0, pitch: 0, parallel })
  const zoom = new Zoom(rig)
  let now = 0
  const depth = () => {
    const ahead = walls.map((wall) => wall + rig.position[2]).filter((distance) => distance > 0)
    return ahead.length > 0 ? Math.min(...ahead) : 500
  }
  const turn = (notches: number, pause = 60) => {
    for (let i = 0; i < Math.abs(notches); i++) {
      zoom.by(Math.sign(notches) * NOTCH, 500, 350, depth(), FARTHEST, (now += pause))
      while (zoom.going) zoom.step(1 / 60)
    }
  }
  return { rig, turn }
}

test('zooming in goes through every wall, and never stops', () => {
  const { rig, turn } = street([20, 28, 90])
  let last = 0
  for (let i = 0; i < 60; i++) {
    turn(-1)
    assert.ok(last - rig.position[2] > 0.5, `notch ${i} moved ${last - rig.position[2]}`)
    last = rig.position[2]
  }
  assert.ok(rig.position[2] < -90)
})

test('zooming out from right against a wall, or from inside a block, is as brisk', () => {
  for (const wall of [0.001, 1e-9]) {
    const { rig, turn } = street([wall])
    turn(20)
    assert.ok(rig.position[2] > 100, `only ${rig.position[2]} away after 20 notches`)
  }
})

test('what comes into sight behind a railing does not throw the camera forward', () => {
  const { rig, turn } = street([5, 400])
  turn(-8)
  assert.ok(rig.position[2] > -60, `${-rig.position[2]} blocks in eight notches`)
  // A fresh look takes the new distance at once.
  const before = rig.position[2]
  turn(-1, 1000)
  assert.ok(before - rig.position[2] > 50)
})

test('zooming out ends far away, and in again works from there at once', () => {
  for (const parallel of [false, true]) {
    const { rig, turn } = street([50], parallel)
    turn(60)
    const far = parallel ? rig.reach : rig.position[2]
    assert.ok(far <= FARTHEST * 1.1)
    turn(-1)
    assert.ok((parallel ? rig.reach : rig.position[2]) < far * 0.85)
  }
})

const event = (more: Partial<Wheel>): Wheel => ({ timeStamp: 0, deltaX: 0, deltaY: 0, deltaMode: 0, ctrlKey: false, ...more })

test('tells a wheel from a trackpad by the first event of a gesture', () => {
  const first = (more: Partial<Wheel>) => new WheelReader().zoomOf(event(more)) !== null
  assert.ok(first({ deltaY: 3, deltaMode: 1 }), 'Firefox, wheel')
  assert.ok(first({ deltaY: 120, wheelDeltaY: -120 }), 'Chrome on Linux and Windows, wheel')
  assert.ok(first({ deltaY: 4.000244140625, wheelDeltaY: -120 }), 'Chrome on a Mac, a gentle wheel')
  assert.ok(!first({ deltaY: 5, wheelDeltaY: -15 }), 'Mac, fingers')
  assert.ok(!first({ deltaY: 80, wheelDeltaY: -240 }), 'Mac, a flick that starts fast')
  assert.ok(!first({ deltaX: 2, deltaY: 7 }), 'fingers going askew')
})

test('a gesture stays what it began as', () => {
  const reader = new WheelReader()
  assert.equal(reader.zoomOf(event({ deltaY: 5, wheelDeltaY: -15 })), null)
  assert.equal(reader.zoomOf(event({ deltaY: 240, wheelDeltaY: -720, timeStamp: 100 })), null)
  assert.notEqual(reader.zoomOf(event({ deltaY: 120, wheelDeltaY: -120, timeStamp: 900 })), null)
})

test('a pinch zooms smoothly, and Ctrl with a real wheel no more than a notch', () => {
  const zoom = (more: Partial<Wheel>) => new WheelReader().zoomOf(event({ ctrlKey: true, ...more }))!
  assert.ok(Math.abs(zoom({ deltaY: -2 }) + 0.022) < 1e-9)
  assert.ok(Math.abs(zoom({ deltaY: 120, wheelDeltaY: -120 })) < 0.25)
  assert.ok(zoom({ deltaY: -3, deltaMode: 1 }) < -0.15)
})
