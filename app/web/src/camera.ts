/**
 * Where we look from, as plain numbers: a position, a heading and a tilt. There is no roll and tilt stops at
 * straight up and down, so the view can't flip over. Every move is made about a point in the world, which
 * keeps that point still on the screen.
 */

import type { Box, Vec3 } from './world.ts'

export const FIELD_OF_VIEW = (50 * Math.PI) / 180
const TAN = Math.tan(FIELD_OF_VIEW / 2)
const RIGHT_ANGLE = Math.PI / 2
const CLOSEST = 1.5
/** Framing leaves the rest of the picture as a margin on both sides. */
const FILL = 0.88
/** A single block is framed from this far, not from up close. */
const SMALLEST_FRAME = 6

export interface Pose {
  position: Vec3
  /** Radians: 0 looks north (-z), a quarter turn looks east (+x). */
  yaw: number
  /** Radians: positive looks up. */
  pitch: number
  /** Distance to what we are looking at: the scale of the parallel projection, and what a flight swings about. */
  reach: number
}

export interface Ray {
  origin: Vec3
  direction: Vec3
}

/** How far along a ray, from `start` on, it goes into a box and out again, or null when it misses it. */
export function crossing({ origin, direction }: Ray, low: Vec3, high: Vec3, start: number): [number, number] | null {
  let [enter, leave] = [start, Infinity]
  for (let axis = 0; axis < 3; axis++) {
    const a = (low[axis] - origin[axis]) / direction[axis]
    const b = (high[axis] - origin[axis]) / direction[axis]
    if (Number.isNaN(a) || Number.isNaN(b)) continue
    enter = Math.max(enter, Math.min(a, b))
    leave = Math.min(leave, Math.max(a, b))
  }
  return enter > leave ? null : [enter, leave]
}

const add = (a: Vec3, b: Vec3, k = 1): Vec3 => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k]
const minus = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
const clamp = (n: number, low: number, high: number) => Math.min(Math.max(n, low), high)

export interface Basis {
  right: Vec3
  up: Vec3
  forward: Vec3
}

export function basisOf(yaw: number, pitch: number): Basis {
  const [sy, cy, sp, cp] = [Math.sin(yaw), Math.cos(yaw), Math.sin(pitch), Math.cos(pitch)]
  return { right: [cy, 0, sy], up: [-sy * sp, cp, cy * sp], forward: [sy * cp, sp, -cy * cp] }
}

export class CameraRig implements Pose {
  position: Vec3 = [60, 60, 80]
  yaw = -0.6
  pitch = -0.45
  reach = 100
  parallel = false
  width = 1
  height = 1
  /** Pixels at the top that a card lies over: framing keeps the build out from under it. */
  covered = 0

  get basis(): Basis {
    return basisOf(this.yaw, this.pitch)
  }

  /** Half the height of the world seen at distance `reach`. */
  get halfHeight(): number {
    return this.reach * TAN
  }

  /** What lies under a point of the picture; x and y in pixels from its top left corner. */
  ray(x: number, y: number): Ray {
    const { right, up, forward } = this.basis
    const across = ((2 * x) / this.width - 1) * (this.width / this.height)
    const above = 1 - (2 * y) / this.height
    if (this.parallel) {
      const plane = add(add(this.position, right, across * this.halfHeight), up, above * this.halfHeight)
      return { origin: plane, direction: forward }
    }
    const aim = add(add(forward, right, across * TAN), up, above * TAN)
    const length = Math.hypot(...aim)
    return { origin: this.position, direction: [aim[0] / length, aim[1] / length, aim[2] / length] }
  }

  orbit(turn: number, tilt: number, pivot: Vec3): void {
    const before = this.basis
    const arm = minus(pivot, this.position)
    const [a, b, c] = [dot(arm, before.right), dot(arm, before.up), dot(arm, before.forward)]
    this.yaw += turn
    this.pitch = clamp(this.pitch + tilt, -RIGHT_ANGLE, RIGHT_ANGLE)
    const { right, up, forward } = this.basis
    this.position = add(add(add(pivot, right, -a), up, -b), forward, -c)
  }

  /** Move with the picture: what was at `held` stays under the pointer after it moved this many pixels. */
  pan(dx: number, dy: number, held: Vec3): void {
    const { right, up, forward } = this.basis
    const depth = this.parallel ? this.reach : Math.max(dot(minus(held, this.position), forward), CLOSEST)
    const size = (2 * TAN * depth) / this.height
    this.position = add(add(this.position, right, -dx * size), up, dy * size)
  }

  /** Scale the distance to what lies `depth` away under (x, y), which stays there. A factor below 1 goes closer. */
  zoom(factor: number, x: number, y: number, depth: number): void {
    if (this.parallel) {
      const before = this.ray(x, y).origin
      this.reach = Math.max(this.reach * factor, CLOSEST)
      this.position = add(this.position, minus(before, this.ray(x, y).origin))
      return
    }
    this.position = add(this.position, this.ray(x, y).direction, depth * (1 - factor))
  }

  /** Where a point of the world is in the picture, in pixels, or null when it is behind us. */
  project(point: Vec3): [x: number, y: number] | null {
    const { right, up, forward } = this.basis
    const arm = minus(point, this.position)
    const depth = this.parallel ? this.reach : dot(arm, forward)
    if (depth <= 0) return null
    const scale = this.height / (2 * TAN * depth)
    return [this.width / 2 + dot(arm, right) * scale, this.height / 2 - dot(arm, up) * scale]
  }

  /** Is this box in the picture: at least a quarter of it, or, from close by, what is in the middle? */
  sees([x0, y0, z0, x1, y1, z1]: Box): boolean {
    const steps = [0.1, 0.3, 0.5, 0.7, 0.9]
    let seen = 0
    for (const i of steps)
      for (const j of steps)
        for (const k of steps) {
          const at = this.project([x0 + (x1 + 1 - x0) * i, y0 + (y1 + 1 - y0) * j, z0 + (z1 + 1 - z0) * k])
          if (at && at[0] >= 0 && at[0] <= this.width && at[1] >= this.covered && at[1] <= this.height) seen++
        }
    if (seen >= steps.length ** 3 / 4) return true
    const middle = this.ray(this.width / 2, this.height / 2)
    return crossing(middle, [x0, y0, z0], [x1 + 1, y1 + 1, z1 + 1], this.parallel ? -Infinity : 0) !== null
  }

  /** The pose that shows the whole box as large as fits, looking in the given direction. */
  framing(box: Box, yaw = this.yaw, pitch = this.pitch): Pose {
    const { right, up, forward } = basisOf(yaw, pitch)
    const [low, high]: [Vec3, Vec3] = [[box[0], box[1], box[2]], [box[3] + 1, box[4] + 1, box[5] + 1]]
    const corners = Array.from({ length: 8 }, (_, i): Vec3 => [i & 1 ? high[0] : low[0], i & 2 ? high[1] : low[1], i & 4 ? high[2] : low[2]])
    const middle = low.map((n, i) => (n + high[i]) / 2) as Vec3
    const tall = TAN * FILL
    const wide = (tall * this.width) / this.height
    const free = Math.max(1 - (2 * this.covered) / this.height, 0)
    // Along each screen axis the view's two sides touch the outermost corners when they start `back` along forward.
    const fit = (axis: Vec3, below: number, above: number) => {
      const lean = this.parallel ? 0 : 1
      const first = Math.max(...corners.map((c) => dot(c, axis) - dot(c, forward) * lean * above))
      const last = Math.min(...corners.map((c) => dot(c, axis) + dot(c, forward) * lean * below))
      return (last - first) / (below + above)
    }
    const back = Math.min(fit(right, wide, wide), fit(up, tall, tall * free))
    const depth = dot(middle, forward)
    const reach = Math.max(this.parallel ? -back : depth - back, SMALLEST_FRAME)
    // The nearer end looks larger, so what is the middle on the screen is found by looking again.
    const centre = (axis: Vec3, aim: number) => {
      let at = dot(middle, axis)
      for (let i = 0; i < 12; i++) {
        const seen = corners.map((c) => (dot(c, axis) - at) / (this.parallel ? reach : dot(c, forward) - depth + reach))
        at += ((Math.max(...seen) + Math.min(...seen)) / 2 - aim) * reach
      }
      return at
    }
    const [x, y] = [centre(right, 0), centre(up, (tall * (free - 1)) / 2)]
    const position = add(add(add([0, 0, 0], right, x), up, y), forward, depth - reach)
    return { position, yaw, pitch, reach }
  }

  get pose(): Pose {
    return { position: this.position, yaw: this.yaw, pitch: this.pitch, reach: this.reach }
  }

  /** Between two poses, `t` from 0 to 1: the point looked at moves in a straight line, the camera swings round it. */
  blend(from: Pose, to: Pose, t: number): void {
    const target = (pose: Pose) => add(pose.position, basisOf(pose.yaw, pose.pitch).forward, pose.reach)
    const [a, b] = [target(from), target(to)]
    const turn = Math.atan2(Math.sin(to.yaw - from.yaw), Math.cos(to.yaw - from.yaw))
    this.yaw = from.yaw + turn * t
    this.pitch = from.pitch + (to.pitch - from.pitch) * t
    this.reach = from.reach * (to.reach / from.reach) ** t
    this.position = add(add(a, minus(b, a), t), this.basis.forward, -this.reach)
  }
}
