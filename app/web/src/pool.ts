/** Meshing in the background: a few workers that are handed the regions nearest to the camera first. */

import type { Mesh } from './mesher.ts'
import type { FromWorker, ToWorker } from './mesher.worker.ts'
import type { BakedModel } from './palette.ts'
import { PADDED, REGION, unpackKey, type Vec3 } from './world.ts'

export interface MeshTarget {
  /** Fills in the region's cells as they are now. False: nothing there, no need to mesh. */
  read(region: number, out: Uint16Array): boolean
  /** Which of those cells to draw, or null for all. */
  readOnly(region: number): Uint16Array<ArrayBuffer> | null
  show(region: number, mesh: Mesh | null): void
}

interface Job {
  target: MeshTarget
  region: number
  distance: number
  /** Asked for again while a worker had it: its result is out of date. */
  stale: boolean
}

const WORKERS = Math.max(1, Math.min(3, navigator.hardwareConcurrency - 1))
/** Enough that a worker never waits for its next region, few enough that the order still follows the camera. */
const JOBS_EACH = 3

export class MeshPool {
  /** Called when results are waiting for `deliver`. */
  onReady: () => void = () => {}

  #workers = Array.from({ length: WORKERS }, () => {
    const worker = new Worker(new URL('./mesher.worker.ts', import.meta.url), { type: 'module' })
    worker.onmessage = (event: MessageEvent<FromWorker>) => this.#finish(worker, event.data)
    return { worker, busy: 0 }
  })
  #waiting = new Map<MeshTarget, Set<number>>()
  #order: Job[] = []
  #running = new Map<number, Job>()
  #done: { job: Job; mesh: Mesh }[] = []
  #spare: Uint16Array<ArrayBuffer>[] = []
  #jobs = 0

  get idle(): boolean {
    return this.#order.length === 0 && this.#running.size === 0 && this.#done.length === 0
  }

  define(models: [number, BakedModel][], reset: boolean): void {
    for (const { worker } of this.#workers) worker.postMessage({ type: 'define', reset, models } satisfies ToWorker)
  }

  request(target: MeshTarget, regions: Iterable<number>, eye: Vec3): void {
    let waiting = this.#waiting.get(target)
    if (waiting === undefined) this.#waiting.set(target, (waiting = new Set()))
    for (const region of regions) {
      this.#outdate(target, region)
      if (waiting.has(region)) continue
      waiting.add(region)
      const centre = unpackKey(region).map((n) => (n + 0.5) * REGION)
      const distance = Math.hypot(...centre.map((n, i) => n - eye[i]))
      this.#order.push({ target, region, distance, stale: false })
    }
    this.#order.sort((a, b) => b.distance - a.distance)
    this.#dispatch()
  }

  /** The region was drawn by other means: whatever is under way for it no longer counts. */
  supersede(target: MeshTarget, region: number): void {
    this.#outdate(target, region)
    if (this.#waiting.get(target)?.delete(region)) {
      this.#order = this.#order.filter((job) => job.target !== target || job.region !== region)
    }
  }

  forget(target: MeshTarget): void {
    this.#waiting.delete(target)
    this.#order = this.#order.filter((job) => job.target !== target)
    for (const job of this.#running.values()) if (job.target === target) job.stale = true
    this.#done = this.#done.filter(({ job }) => job.target !== target)
  }

  /** Hands finished meshes to their targets until about `budget` words have gone to the graphics card. */
  deliver(budget: number): void {
    let sent = 0
    let used = 0
    for (; used < this.#done.length && sent < budget; used++) {
      const { job, mesh } = this.#done[used]
      if (job.stale) continue
      job.target.show(job.region, mesh)
      sent += mesh.data.length + 1024
    }
    this.#done.splice(0, used)
  }

  get hasResults(): boolean {
    return this.#done.length > 0
  }

  #outdate(target: MeshTarget, region: number): void {
    for (const job of this.#running.values()) if (job.target === target && job.region === region) job.stale = true
    for (const { job } of this.#done) if (job.target === target && job.region === region) job.stale = true
  }

  #dispatch(): void {
    while (this.#order.length > 0) {
      const free = this.#workers.reduce((a, b) => (b.busy < a.busy ? b : a))
      if (free.busy >= JOBS_EACH) return
      const job = this.#order.pop()!
      this.#waiting.get(job.target)?.delete(job.region)
      const cells = this.#spare.pop() ?? new Uint16Array(PADDED ** 3)
      if (!job.target.read(job.region, cells)) {
        this.#spare.push(cells)
        job.target.show(job.region, null)
        continue
      }
      this.#running.set(++this.#jobs, job)
      free.busy++
      const only = job.target.readOnly(job.region)
      free.worker.postMessage({ type: 'mesh', job: this.#jobs, cells, only } satisfies ToWorker, [cells.buffer])
    }
  }

  #finish(worker: Worker, { job: number, cells, data, counts }: FromWorker): void {
    this.#workers.find((w) => w.worker === worker)!.busy--
    this.#spare.push(cells)
    const job = this.#running.get(number)!
    this.#running.delete(number)
    if (!job.stale) this.#done.push({ job, mesh: { data, counts } })
    this.#dispatch()
    this.onReady()
  }
}
