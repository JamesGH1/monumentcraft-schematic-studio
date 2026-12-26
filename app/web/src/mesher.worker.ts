import { meshRegion } from './mesher.ts'
import { type BakedModel, Palette } from './palette.ts'

export type ToWorker =
  | { type: 'define'; reset: boolean; models: [number, BakedModel][] }
  | { type: 'mesh'; job: number; cells: Uint16Array<ArrayBuffer>; only: Uint16Array<ArrayBuffer> | null }

export interface FromWorker {
  job: number
  cells: Uint16Array<ArrayBuffer>
  data: Uint32Array<ArrayBuffer>
  counts: [number, number, number]
}

const palette = new Palette()

self.onmessage = ({ data: message }: MessageEvent<ToWorker>) => {
  if (message.type === 'define') {
    if (message.reset) palette.reset()
    for (const [id, model] of message.models) palette.define(id, model)
    return
  }
  const { job, cells, only } = message
  const mesh = meshRegion(cells, palette, only)
  const answer: FromWorker = { job, cells, ...mesh }
  self.postMessage(answer, { transfer: [cells.buffer, mesh.data.buffer] })
}
