/**
 * Moving about with a mouse, a trackpad or fingers.
 *
 * Mouse: the right button orbits, the middle one pans (or right with Shift), the wheel zooms.
 * Trackpad: two fingers orbit, with Shift they pan, a pinch zooms.
 * Touch: one finger orbits, two pan and zoom.
 * The left button belongs to the tool; where the tool doesn't want it, it orbits too.
 */

import type { Pose } from './camera.ts'
import type { Viewport } from './viewport.ts'
import { WheelReader } from './wheel.ts'
import type { Vec3 } from './world.ts'
import { Zoom } from './zoom.ts'

export interface ToolHands {
  /** The left button went down on (x, y). True: the tool follows this drag, and `release` ends it. */
  press(x: number, y: number, event: PointerEvent): boolean
  drag(x: number, y: number, event: PointerEvent): void
  release(): void
  /** The drag was broken off: undo it. */
  cancel(): void
  /** A click (left or middle) or touch that didn't move, and that `press` didn't take. */
  tap(x: number, y: number, event: PointerEvent): void
  hover(x: number, y: number): void
  leave(): void
}

/** What the camera asks about the build. */
export interface Terrain {
  /** The surface under a point of the picture. */
  surfaceAt(x: number, y: number): Vec3 | null
  /** How far away it is, or what comes nearest to an answer when there is nothing. */
  depthAt(x: number, y: number): number
  /** No need to go farther out than this. */
  farthest(): number
}

const RADIANS_PER_PIXEL = 0.0065
/** Trackpads turn slower: fingers travel farther than a hand on a mouse. */
const RADIANS_PER_SCROLLED_PIXEL = 0.004
const TAP_PIXELS = 5
const FLIGHT_SECONDS = 0.25

type Drag = 'orbit' | 'pan' | 'tool'
interface Finger {
  x: number
  y: number
}

export class Controls {
  readonly #viewport: Viewport
  readonly #surface: HTMLElement
  readonly #hands: ToolHands
  readonly #terrain: Terrain
  readonly #zoom: Zoom
  readonly #wheels = new WheelReader()
  readonly #pivotMark = document.createElement('div')
  readonly #fingers = new Map<number, Finger>()
  #drag: Drag | null = null
  #anchor: Vec3 = [0, 0, 0]
  #start: Finger = { x: 0, y: 0 }
  #moved = false
  #flight: { from: Pose; to: Pose; done: number } | null = null
  /** The camera moved. */
  onMove: () => void = () => {}

  constructor(viewport: Viewport, surface: HTMLElement, hands: ToolHands, terrain: Terrain) {
    this.#viewport = viewport
    this.#surface = surface
    this.#hands = hands
    this.#terrain = terrain
    this.#zoom = new Zoom(viewport.rig)
    this.#pivotMark.className = 'pivot'
    this.#pivotMark.hidden = true
    surface.append(this.#pivotMark)
    surface.addEventListener('pointerdown', (e) => this.#down(e))
    surface.addEventListener('pointermove', (e) => this.#move(e))
    surface.addEventListener('pointerup', (e) => this.#up(e))
    surface.addEventListener('pointercancel', (e) => this.#abort(e))
    surface.addEventListener('pointerleave', () => hands.leave())
    surface.addEventListener('contextmenu', (e) => e.preventDefault())
    surface.addEventListener('auxclick', (e) => e.preventDefault())
    surface.addEventListener('wheel', (e) => this.#wheel(e), { passive: false })
    this.#listenToSafari()
    viewport.steps.push((seconds) => this.#step(seconds))
  }

  get dragging(): boolean {
    return this.#drag !== null
  }

  /** Swing over to a new pose, or be there at once for people who asked for less motion. */
  flyTo(pose: Pose): void {
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
    this.#zoom.stop()
    this.#flight = { from: this.#viewport.rig.pose, to: pose, done: calm ? 1 : 0 }
    this.#viewport.invalidate()
  }

  /** What the camera turns about when dragging from (x, y): the block there, else what is in the middle. */
  #pivot(x: number, y: number): Vec3 {
    const { rig } = this.#viewport
    const { origin, direction } = rig.ray(rig.width / 2, rig.height / 2)
    const middle = () => {
      const depth = rig.parallel ? rig.reach : this.#terrain.depthAt(rig.width / 2, rig.height / 2)
      return origin.map((n, i) => n + direction[i] * depth) as Vec3
    }
    return this.#terrain.surfaceAt(x, y) ?? this.#terrain.surfaceAt(rig.width / 2, rig.height / 2) ?? middle()
  }

  #down(event: PointerEvent): void {
    this.#surface.focus({ preventScroll: true })
    const [x, y] = this.#viewport.pointAt(event)
    this.#fingers.set(event.pointerId, { x, y })
    if (this.#fingers.size > 1) {
      if (this.#drag === 'tool') this.#hands.cancel()
      this.#begin('pan', this.#centre())
      this.#moved = true
      return
    }
    this.#surface.setPointerCapture(event.pointerId)
    this.#flight = null
    this.#start = { x, y }
    this.#moved = false
    const left = event.button === 0 && !event.altKey
    if (left && event.pointerType !== 'touch' && this.#hands.press(x, y, event)) this.#drag = 'tool'
    else if (event.button === 1 || (event.button === 2 && event.shiftKey)) this.#begin('pan', { x, y })
    else this.#begin('orbit', { x, y })
  }

  #begin(drag: 'orbit' | 'pan', at: Finger): void {
    this.#drag = drag
    this.#anchor = this.#pivot(at.x, at.y)
  }

  #centre(): Finger {
    const all = [...this.#fingers.values()]
    return { x: all.reduce((sum, f) => sum + f.x, 0) / all.length, y: all.reduce((sum, f) => sum + f.y, 0) / all.length }
  }

  #spread(): number {
    const [a, b] = this.#fingers.values()
    return Math.max(Math.hypot(a.x - b.x, a.y - b.y), 10)
  }

  #move(event: PointerEvent): void {
    const [x, y] = this.#viewport.pointAt(event)
    const finger = this.#fingers.get(event.pointerId)
    if (finger === undefined) {
      if (event.pointerType !== 'touch') this.#hands.hover(x, y)
      return
    }
    if (this.#fingers.size > 1) {
      const [before, width] = [this.#centre(), this.#spread()]
      Object.assign(finger, { x, y })
      const after = this.#centre()
      this.#viewport.rig.pan(after.x - before.x, after.y - before.y, this.#anchor)
      this.#zoomBy(Math.log(width / this.#spread()), after.x, after.y, event.timeStamp)
      this.#zoom.step(Infinity)
      this.#changed()
      return
    }
    const [dx, dy] = [x - finger.x, y - finger.y]
    if (!this.#moved) {
      if (Math.hypot(x - this.#start.x, y - this.#start.y) < TAP_PIXELS && this.#drag !== 'tool') return
      this.#moved = true
      if (this.#drag === 'orbit') this.#showPivot()
    }
    Object.assign(finger, { x, y })
    if (this.#drag === 'tool') {
      this.#hands.drag(x, y, event)
      return
    }
    if (this.#drag === 'pan') this.#viewport.rig.pan(dx, dy, this.#anchor)
    else this.#viewport.rig.orbit(dx * RADIANS_PER_PIXEL, -dy * RADIANS_PER_PIXEL, this.#anchor)
    this.#changed()
  }

  #showPivot(): void {
    this.#pivotMark.style.transform = `translate(${this.#start.x}px, ${this.#start.y}px)`
    this.#pivotMark.hidden = this.#terrain.surfaceAt(this.#start.x, this.#start.y) === null
  }

  #up(event: PointerEvent): void {
    const [x, y] = this.#viewport.pointAt(event)
    this.#fingers.delete(event.pointerId)
    this.#pivotMark.hidden = true
    if (this.#fingers.size > 0) {
      // From two fingers to one: go on orbiting from here, without a jump.
      const [left] = this.#fingers.values()
      this.#begin('orbit', left)
      return
    }
    const drag = this.#drag
    this.#drag = null
    if (drag === 'tool') this.#hands.release()
    else if (!this.#moved && event.button !== 2) this.#hands.tap(x, y, event)
    if (event.pointerType !== 'touch') this.#hands.hover(x, y)
  }

  #abort(event: PointerEvent): void {
    this.#fingers.delete(event.pointerId)
    this.#pivotMark.hidden = true
    if (this.#drag === 'tool') this.#hands.cancel()
    if (this.#fingers.size === 0) this.#drag = null
  }

  #wheel(event: WheelEvent): void {
    event.preventDefault()
    this.#flight = null
    const [x, y] = this.#viewport.pointAt(event)
    const { rig } = this.#viewport
    const zoom = this.#wheels.zoomOf(event)
    if (zoom !== null) this.#zoomBy(zoom, x, y, event.timeStamp)
    else if (event.shiftKey) rig.pan(-event.deltaX, -event.deltaY, this.#pivot(x, y))
    else {
      const [turn, tilt] = [-event.deltaX * RADIANS_PER_SCROLLED_PIXEL, event.deltaY * RADIANS_PER_SCROLLED_PIXEL]
      rig.orbit(turn, tilt, this.#pivot(x, y))
    }
    this.#changed()
  }

  /** Safari alone tells of a pinch in events of its own. */
  #listenToSafari(): void {
    let scale = 1
    const on = (name: string, listener: (event: MouseEvent & { scale: number }) => void) =>
      this.#surface.addEventListener(name, (event) => {
        event.preventDefault()
        listener(event as MouseEvent & { scale: number })
      })
    on('gesturestart', () => (scale = 1))
    on('gesturechange', (event) => {
      this.#zoomBy(Math.log(scale / event.scale), ...this.#viewport.pointAt(event), event.timeStamp)
      scale = event.scale
      this.#changed()
    })
  }

  #zoomBy(amount: number, x: number, y: number, now: number): void {
    this.#zoom.by(amount, x, y, this.#terrain.depthAt(x, y), this.#terrain.farthest(), now)
  }

  zoomStep(amount: number): void {
    const { width, height } = this.#viewport.rig
    this.#zoomBy(amount, width / 2, height / 2, performance.now())
    this.#changed()
  }

  #step(seconds: number): boolean {
    if (this.#flight) {
      const flight = this.#flight
      flight.done = Math.min(1, flight.done + seconds / FLIGHT_SECONDS)
      const eased = 1 - (1 - flight.done) ** 3
      this.#viewport.rig.blend(flight.from, flight.to, eased)
      if (flight.done === 1) this.#flight = null
      this.onMove()
      return this.#flight !== null
    }
    if (!this.#zoom.going) return false
    this.#zoom.step(seconds)
    this.onMove()
    return this.#zoom.going
  }

  #changed(): void {
    this.onMove()
    this.#viewport.invalidate()
  }
}
