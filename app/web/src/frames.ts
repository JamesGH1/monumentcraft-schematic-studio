/** Binary frames: a four-letter kind, version and count, then `i32 sx sy sz` + `u16[4096]` per section. */

import { packKey, type Section, type Sections, type Vec3 } from './world.ts'

export type FrameKind = 'SSB1' | 'SSD1' | 'SSP1'

export interface Frame {
  kind: FrameKind
  version: number
  /** Views into the frame's own buffer; an all-zero section means "now empty". */
  sections: Map<number, Section>
}

const HEADER = 12
const STRIDE = 12 + 4096 * 2

export function parseFrame(buffer: ArrayBuffer): Frame {
  if (buffer.byteLength < HEADER) throw new Error('The server sent a block frame that is too short.')
  const header = new DataView(buffer)
  const kind = String.fromCharCode(...new Uint8Array(buffer, 0, 4))
  if (kind !== 'SSB1' && kind !== 'SSD1' && kind !== 'SSP1') throw new Error(`Unknown block frame "${kind}".`)
  const version = header.getUint32(4, true)
  const count = header.getUint32(8, true)
  if (buffer.byteLength !== HEADER + count * STRIDE) {
    throw new Error(`A block frame says ${count} sections but is ${buffer.byteLength} bytes long.`)
  }
  const sections = new Map<number, Section>()
  for (let i = 0; i < count; i++) {
    const at = HEADER + i * STRIDE
    const [x, y, z] = new Int32Array(buffer, at, 3)
    sections.set(packKey(x, y, z), new Uint16Array(buffer, at + 12, 4096))
  }
  return { kind, version, sections }
}

/** Sections we hold, brought up to date with a frame that has only those that changed. */
export function patched(held: Sections, changed: Sections, gone: Vec3[] = []): Map<number, Section> {
  const now = new Map([...held, ...changed])
  for (const section of gone) now.delete(packKey(...section))
  return now
}
