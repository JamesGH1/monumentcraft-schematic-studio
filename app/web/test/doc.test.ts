import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'
import { Doc } from '../src/doc.ts'
import { parseFrame, patched } from '../src/frames.ts'
import type { BakedModel } from '../src/palette.ts'
import { patchBox, patchCells, sameIn } from '../src/tools/edits.ts'
import { leftAlone } from '../src/text.ts'
import { packKey, type Section } from '../src/world.ts'

const cube: BakedModel = { cube: [1, 1, 1, 1, 1, 1], solid: 63, layer: 0, quads: [], group: 0 }
const HERE = packKey(0, 0, 0)

const section = (cells: Record<number, number>): Section => {
  const out = new Uint16Array(4096)
  for (const [index, id] of Object.entries(cells)) out[Number(index)] = id
  return out
}

let doc: Doc
beforeEach(async () => {
  doc = new Doc(async (states) => states.map(() => cube))
  await doc.load(1, ['minecraft:air', 'minecraft:stone'], new Map([[HERE, section({ 0: 1 })]]))
  await doc.prepare(['minecraft:dirt'])
  doc.dirty.clear()
  doc.shaded.clear()
})

const dirtAt = (x: number) => patchCells([{ cell: [x, 0, 0], id: doc.idOf('minecraft:dirt') }])

test('an edit shows at once and stays while the server catches up, whichever of its messages comes first', async () => {
  const edit = doc.edit(dirtAt(1))
  assert.equal(doc.nameAt(1, 0, 0), 'minecraft:dirt')
  assert.equal(doc.blocks, 2)
  doc.settle(edit, 2)
  assert.equal(doc.nameAt(1, 0, 0), 'minecraft:dirt', 'answered, but its blocks are still on the way')
  await doc.learn(2, ['minecraft:dirt'])
  doc.receive(2, new Map([[HERE, section({ 0: 1, 1: 2 })]]))
  assert.equal(doc.idAt([1, 0, 0]), 2)
  assert.equal(doc.blocks, 2)
})

test('a refused edit is taken back, and later ones stay', () => {
  const refused = doc.edit(dirtAt(1))
  doc.edit(dirtAt(2))
  doc.withdraw(refused)
  assert.deepEqual([1, 2].map((x) => doc.nameAt(x, 0, 0)), ['minecraft:air', 'minecraft:dirt'])
})

test("somebody else's change doesn't wipe out an edit of ours that is still on its way", () => {
  doc.edit(dirtAt(1))
  doc.receive(2, new Map([[HERE, section({ 0: 1, 5: 1 })]]))
  assert.deepEqual([1, 5].map((x) => doc.nameAt(x, 0, 0)), ['minecraft:dirt', 'minecraft:stone'])
})

test('only regions that look different are drawn again', () => {
  doc.edit(dirtAt(5))
  assert.deepEqual([...doc.dirty], [packKey(0, -1, 0), packKey(0, 0, -1), HERE])
  assert.deepEqual([...doc.shaded], [packKey(0, -1, -1)], 'across an edge there are only shadows')
  doc.dirty.clear()
  doc.receive(2, new Map([[packKey(0, 0, 0), section({ 0: 1 })]]))
  assert.equal(doc.dirty.size, 0)
})

test('the bounds follow blocks out and back in', () => {
  const edit = doc.edit(dirtAt(300))
  assert.deepEqual(doc.bounds, [0, 0, 0, 300, 0, 0])
  doc.withdraw(edit)
  assert.ok(doc.loose)
  doc.tighten()
  assert.deepEqual(doc.bounds, [0, 0, 0, 0, 0, 0])
})

test('fills reach just the cells they should', () => {
  const touched = (where: Parameters<typeof patchBox>[2]) =>
    [...patchBox([0, 0, 0, 3, 3, 3], 9, where, doc.view).values()].flatMap((cells) => [...cells]).filter((id) => id === 9)
  const counts = (['all', 'air', 'solid', 'walls', 'shell'] as const).map((where) => touched(where).length)
  assert.deepEqual(counts, [64, 63, 1, 48, 56])
})

test('frames are read as written, and broken ones refused', () => {
  const buffer = new ArrayBuffer(12 + 12 + 8192)
  const view = new DataView(buffer)
  for (const [i, letter] of [...'SSD1'].entries()) view.setUint8(i, letter.charCodeAt(0))
  view.setUint32(4, 77, true)
  view.setUint32(8, 1, true)
  ;[-3, 4, -5].forEach((n, i) => view.setInt32(12 + i * 4, n, true))
  view.setUint16(24 + 2 * 4095, 513, true)
  const frame = parseFrame(buffer)
  assert.deepEqual([frame.kind, frame.version], ['SSD1', 77])
  assert.equal(frame.sections.get(packKey(-3, 4, -5))?.[4095], 513)
  assert.throws(() => parseFrame(buffer.slice(0, 5000)), /says 1 sections/)
  assert.throws(() => parseFrame(new TextEncoder().encode('{"error": 1}').buffer), /Unknown block frame/)
})

test('a suggestion is brought up to date with the sections that changed', () => {
  const [a, b, c, newer] = [1, 2, 3, 4].map((id) => section({ 0: id }))
  const [at, beside, above] = [packKey(0, 0, 0), packKey(1, 0, 0), packKey(0, 1, 0)]
  const now = patched(new Map([[at, a], [beside, b]]), new Map([[at, newer], [above, c]]), [[1, 0, 0]])
  assert.deepEqual([...now], [[at, newer], [above, c]])
})

test('tells whether a box holds the same in the design as in what is shown', () => {
  const shown = new Map([[HERE, section({ 0: 1, 5: 9 })]])
  assert.ok(sameIn([0, 0, 0, 4, 20, 4], shown, doc.view))
  assert.ok(!sameIn([0, 0, 0, 5, 0, 0], shown, doc.view))
})

test('says in words what an undo left alone', () => {
  assert.equal(leftAlone(0, []), '')
  assert.equal(
    leftAlone(1200, ['parts tower', 'order of the parts']),
    'Changed since then, so left as it is: 1,200 blocks, the part “tower” and the order of the parts.',
  )
})
