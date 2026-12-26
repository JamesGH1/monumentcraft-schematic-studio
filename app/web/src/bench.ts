/**
 * `?bench`: drives the open design by script and leaves its numbers in `window.__bench`.
 * It edits for real, and undoes each edit.
 */

import type { Editor } from './editor.ts'

declare global {
  interface Window {
    __bench?: Record<string, unknown>
  }
}

interface Spread {
  n: number
  median: number
  p95: number
  max: number
}

const ORBIT_FRAMES = 360
const EDITS = 40

const round = (n: number) => Math.round(n * 100) / 100

function spread(values: number[]): Spread {
  const sorted = values.toSorted((a, b) => a - b)
  const at = (share: number) => round(sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * share))])
  return { n: sorted.length, median: at(0.5), p95: at(0.95), max: at(1) }
}

const nextFrame = () => new Promise<number>(requestAnimationFrame)
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms))

/** Runs `step` once per frame; gives the time between frames and the script time inside them. */
async function animate(editor: Editor, frames: number, step: (i: number) => void) {
  const { viewport } = editor.view
  const intervals: number[] = []
  const work: number[] = []
  let last = await nextFrame()
  for (let i = 0; i < frames; i++) {
    const start = performance.now()
    step(i)
    // Drawn here and not by `invalidate`, so that what is timed is exactly one frame's work.
    viewport.drawNow(last)
    work.push(performance.now() - start)
    const now = await nextFrame()
    intervals.push(now - last)
    last = now
  }
  return { interval: spread(intervals), work: spread(work), fps: round(1000 / (intervals.reduce((a, b) => a + b) / frames)) }
}

export async function runBench(editor: Editor, openedMs: number): Promise<void> {
  const { view, doc, tools } = editor
  const { viewport } = view
  const { rig } = viewport
  const box = view.bounds.value!
  const centre: [number, number, number] = [(box[0] + box[3]) / 2, (box[1] + box[4]) / 2, (box[2] + box[5]) / 2]
  const closer = (factor: number) =>
    rig.zoom(factor, rig.width / 2, rig.height / 2, Math.hypot(...centre.map((n, i) => n - rig.position[i])))
  await pause(700)

  const orbit = await animate(editor, ORBIT_FRAMES, () => rig.orbit((2 * Math.PI) / ORBIT_FRAMES, 0, centre))
  const whole = { ...viewport.renderer.info.render }
  const zoom = await animate(editor, 120, (i) => closer(i < 60 ? 0.96 : 1 / 0.96))
  const pan = await animate(editor, 120, (i) => rig.pan(i < 60 ? 6 : -6, 0, centre))
  const height = box[4] - box[1]
  const cut = await animate(editor, 2 * height, (i) =>
    view.setSlice({ bottom: box[1], top: i < height ? box[4] - i : box[1] + i - height }),
  )
  view.setSlice(null)

  closer(0.5)
  viewport.invalidate()
  await pause(300)
  editor.tool.value = 'erase'
  const click: number[] = []
  const work: number[] = []
  const answered: number[] = []
  for (let i = 0; i < EDITS; i++) {
    const [x, y] = [rig.width * (0.3 + 0.4 * ((i * 0.618) % 1)), rig.height * (0.4 + 0.2 * ((i * 0.377) % 1))]
    if (!view.pick(x, y)) continue
    // Clicks come at any moment within a frame.
    await pause(20 + ((i * 7) % 16))
    const version = doc.version
    const start = performance.now()
    const drawn = new Promise<number>((done) => {
      viewport.onDrawn = () => done(performance.now())
    })
    tools.press(x, y, new PointerEvent('pointerdown'))
    tools.release()
    const pressed = performance.now() - start
    click.push((await drawn) - start)
    work.push(pressed + viewport.lastFrameMs)
    while (doc.version === version) await pause(1)
    answered.push(performance.now() - start)
    await editor.undo()
    await pause(10)
  }
  viewport.onDrawn = () => {}
  editor.tool.value = 'look'
  window.__bench = {
    design: editor.slug,
    blocks: doc.blocks,
    size: [rig.width, rig.height],
    openedMs,
    draws: whole.calls,
    triangles: whole.triangles,
    orbit,
    zoom,
    pan,
    cut,
    edit: { clickToDrawn: spread(click), scriptWork: spread(work), serverAnswer: spread(answered) },
  }
}
