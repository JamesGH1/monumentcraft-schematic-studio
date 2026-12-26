/**
 * Zooming towards what is under the pointer. The step follows the distance to it, so that a ship and a door
 * knob come closer equally fast, but never falls below a walking pace: we pass through a wall instead of
 * sticking to it, and back out the same way.
 */

import type { CameraRig } from './camera.ts'

/** Nearer than this, in blocks, things come closer as if they were this far. */
const NEAREST = 4
/** How fast the pace may pick up when something farther away comes under the pointer, as behind a wall or a railing. */
const LEAP = 2
/** Longer than this without zooming, in milliseconds, and the pace starts afresh. */
const PAUSE = 350
/** Seconds for a wheel notch to be half done. */
const HALF_TIME = 0.03

export class Zoom {
  readonly #rig: CameraRig
  #left = 0
  #at: [number, number] = [0, 0]
  #depth = 0
  #last = -Infinity

  constructor(rig: CameraRig) {
    this.#rig = rig
  }

  /** Ask for more: `amount` is the logarithm of the distance, below 0 goes closer; `depth` is how far (x, y) is. */
  by(amount: number, x: number, y: number, depth: number, farthest: number, now: number): void {
    const goingOn = now - this.#last < PAUSE
    this.#last = now
    this.#at = [x, y]
    this.#depth = Math.max(goingOn ? Math.min(depth, this.#depth * Math.exp(LEAP * Math.abs(amount))) : depth, NEAREST)
    // Turning round takes effect at once.
    if (amount * this.#left < 0) this.#left = 0
    const far = this.#rig.parallel ? this.#rig.reach : this.#depth
    this.#left = Math.min(this.#left + amount, Math.max(Math.log(farthest / far), 0))
  }

  /** Part of a frame, while it is going. */
  step(seconds: number): void {
    const small = Math.abs(this.#left) < 0.002
    const now = small ? this.#left : this.#left * (1 - 0.5 ** (seconds / HALF_TIME))
    this.#left -= now
    this.#rig.zoom(Math.exp(now), ...this.#at, this.#depth)
    this.#depth = Math.max(this.#depth * Math.exp(now), NEAREST)
  }

  get going(): boolean {
    return this.#left !== 0
  }

  stop(): void {
    this.#left = 0
  }
}
