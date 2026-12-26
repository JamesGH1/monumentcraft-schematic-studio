/** What a wheel event means: browsers report mouse wheels, trackpads and pinches all the same way. */

const PER_PIXEL = 0.0022
const PER_PINCHED_PIXEL = 0.011
const PIXELS_PER_LINE = 33
/** The most one event may zoom. Ctrl with a real wheel comes in as an enormous pinch: it gets a notch's worth. */
const MOST = 0.5
const MOST_PINCHED = 0.22
/** Without better signs, a first scroll this long, in pixels, is a wheel's: fingers start gently. */
const NOTCH = 60
/** Milliseconds without an event that end a gesture. */
const PAUSE = 250

const LINES = 1

export interface Wheel {
  timeStamp: number
  deltaX: number
  deltaY: number
  deltaMode: number
  ctrlKey: boolean
  wheelDeltaY?: number
}

export class WheelReader {
  #last = -Infinity
  #isWheel = false

  /** How much to zoom (as a logarithm, below 0 closer), or null for two fingers moving over a trackpad. */
  zoomOf(event: Wheel): number | null {
    // `deltaMode` first: Firefox tells the truth about a wheel only to those who ask for it before the distance.
    const inLines = event.deltaMode >= LINES
    const pixels = inLines ? event.deltaY * PIXELS_PER_LINE : event.deltaY
    if (event.ctrlKey) {
      const pinched = inLines ? pixels * PER_PIXEL : pixels * PER_PINCHED_PIXEL
      return Math.min(Math.max(pinched, -MOST_PINCHED), MOST_PINCHED)
    }
    if (!this.#reads(event, inLines)) return null
    return Math.min(Math.max(pixels * PER_PIXEL, -MOST), MOST)
  }

  /** Decided once per gesture, by its first event. */
  #reads(event: Wheel, inLines: boolean): boolean {
    const goingOn = event.timeStamp - this.#last < PAUSE
    this.#last = event.timeStamp
    if (goingOn) return this.#isWheel
    const notches = event.wheelDeltaY ?? 0
    // On a Mac fingers always report three times the distance here, and a wheel never does.
    const fingers = notches !== 0 && notches === -3 * event.deltaY
    const steps = notches !== 0 && notches % 120 === 0
    this.#isWheel = inLines || (event.deltaX === 0 && !fingers && (steps || Math.abs(event.deltaY) >= NOTCH))
    return this.#isWheel
  }
}
