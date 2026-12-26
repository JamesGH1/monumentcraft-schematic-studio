/** James and an AI on one design: suggestions as they come, grow, go and land; parts; and edits left behind. */

import assert from 'node:assert/strict'
import type { Page } from './page.ts'

const DESIGN = 'shared'
/** As wide and high as asked for, on more blocks than an AI may change by itself. */
const TOWER = `from studio_gen import param
PARAMS = {"height": param(12, 4, 40, "blocks"), "thick": param(9, 9, 15, "blocks")}
def build(p, b):
    b.box((0, 0, 0), (p.thick - 1, p.height - 1, p.thick - 1), "minecraft:stone_bricks")
`

export async function together(page: Page): Promise<void> {
  const { ai, check, get, key, notice, pose, press, run, settle } = page
  const small = (x: number, block = 'minecraft:gold_block', label = 'A gold block') =>
    ai('blocks_edit', DESIGN, { ops: [{ op: 'set', cells: [[x, 0, -4, block]] }], label })
  const tower = (id: string, more: object, label: string) => ai('part_put', DESIGN, { id, generator: 'tower', label, ...more })
  const bar = () => get("document.querySelector('.suggestion').innerText")
  const accept = async () => {
    await press('Accept', '.suggestion')
    await settle()
    assert.equal(await get('$.proposal.value'), null)
  }

  await ai('design_create', DESIGN, { name: 'Shared' })
  await ai('generator_write', DESIGN, { name: 'tower', code: TOWER, label: 'A tower' })
  await page.open(DESIGN)

  await check('the first suggestion for an empty design is shown as it would be, and comparing moves nothing', async () => {
    await tower('tower', {}, 'A tower')
    assert.equal(await get('$.view.review.value'), 'after')
    await page.pause(400)
    assert.ok(await get('$.view.sees($.proposal.value.box)'))
    const before = await pose()
    for (const name of ['Before', 'Difference', 'After']) {
      await press(name)
      assert.equal(await pose(), before, name)
    }
    await accept()
    assert.equal(await pose(), before)
    assert.match(await notice(), /^Done: A tower/)
  })

  await check('Undo on a notice takes back that change and no other', async () => {
    await press('Undo', '.notice')
    assert.match(await notice(), /^Took back: A tower\./)
    assert.equal(await get('$.doc.blocks'), 0)
    await run('await $.redo()')
    await small(-3)
    assert.match(await notice(), /^Claude Code: A gold block\./)
    await run("await $.apply('Mine', [{ op: 'set', cells: [[-5, 0, -4, 'minecraft:stone']] }])")
    await press('Undo', '.notice')
    assert.deepEqual(await get('[-3, -5].map((x) => $.doc.nameAt(x, 0, -4))'), ['minecraft:air', 'minecraft:stone'])
  })

  await check('an undo that finds nothing left says so', async () => {
    await small(-3)
    const version = await get('$.doc.version')
    await run("await $.apply('Over it', [{ op: 'set', cells: [[-3, 0, -4, 'minecraft:stone']] }])")
    await run(`await $.undo(${version})`)
    assert.match(await notice(), /^Took back nothing of “A gold block”\. Changed since then, so left as it is: 1 block\./)
  })

  await check('a new suggestion out of sight is flown to once, and not again when it grows', async () => {
    await run('$.view.frame([0, 0, 0, 8, 11, 8])')
    await page.pause(400)
    await tower('far', { at: [300, 0, 0] }, 'A second tower')
    await page.pause(400)
    assert.ok(await get('$.view.sees([300, 0, 0, 308, 11, 8])'))
    await run('$.view.frame([0, 0, 0, 8, 11, 8])')
    await page.pause(400)
    const before = await pose()
    await small(280)
    await small(281, 'minecraft:gold_block', 'And another')
    assert.equal(await pose(), before)
  })

  await check('a suggestion that grew lists its steps, and is drawn whole from what changed', async () => {
    assert.match(await bar(), /3 steps[^]*A second tower[^]*A gold block[^]*And another/)
    const shown = () => get('[[...$.view.sections].length, $.view.blocks.value, $.view.nameAt([300, 11, 8]), $.view.nameAt([281, 0, -4])]')
    const now = await shown()
    assert.deepEqual(now.slice(2), ['minecraft:stone_bricks', 'minecraft:gold_block'])
    await page.open(DESIGN)
    await page.until('$.proposal.value')
    await settle()
    assert.deepEqual(await shown(), now)
  })

  await check('Fill, Replace and Delete work on what one sees', async () => {
    await run("$.selection.value = [300, 0, 0, 308, 3, 8]; $.showReview('after')")
    await key('Delete')
    await settle()
    assert.match(await notice(), /only a suggestion/)
    assert.equal(await get('$.view.review.value'), 'before')
    await run("$.showReview('after')")
    await press('Replace')
    assert.match(await get("document.querySelector('.floating').textContent"), /no blocks in the selection/)
    assert.equal(await get('$.view.review.value'), 'before')
    await run("document.querySelector('.floating').hidePopover(); $.selection.value = null")
  })

  await check('the export says what is not in the file', async () => {
    await run('HTMLAnchorElement.prototype.click = () => {}')
    await press('Export')
    await page.until("/is ready/.test($.notice.value?.text)", 10)
    assert.match(await notice(), /^shared\.litematic is ready: 1 KB\. Claude Code’s suggestion isn’t in it/)
    await run(`$.source.value = { ...$.source.value, problems: ["part 'tower' can't be built: …"] }; $.notice.value = null`)
    await press('Export')
    await page.until("/is ready/.test($.notice.value?.text)", 10)
    assert.match(await notice(), /Not in it: the part “tower”, which can’t be built\./)
    await run('$.source.value = { ...$.source.value, problems: [] }')
  })

  await check('a suggestion that is withdrawn says so', async () => {
    await ai('proposal_withdraw', DESIGN, {})
    assert.equal(await notice(), 'Claude Code withdrew its suggestion.')
  })

  await check('a suggestion does not pull James away while he builds', async () => {
    await run('$.view.frame([0, 0, 0, 8, 11, 8])')
    await page.pause(400)
    await key('b')
    const before = await pose()
    await tower('far', { at: [300, 0, 0] }, 'A second tower')
    assert.equal(await pose(), before)
    assert.equal(await get("document.querySelectorAll('.suggestion .calling').length"), 1)
    await press('Show where')
    await page.pause(300)
    assert.ok(await get('$.view.sees([300, 0, 0, 308, 11, 8])'))
    assert.equal(await get('$.view.review.value'), 'difference')
    await accept()
  })

  await check('after a click with the mouse the keys belong to the picture', async () => {
    await press('Parts')
    await press('Undo', '.topbar')
    await press('Redo', '.topbar')
    assert.ok(await get("document.activeElement.classList.contains('surface')"))
    await run("document.querySelector('.strip button').focus(); document.querySelector('.strip button').click()")
    assert.ok(await get("document.activeElement.closest('.strip') !== null"), 'the keyboard stays where it is')
  })

  await check('a part shows where it is, and is removed on the second click', async () => {
    await press('Show', '.part')
    await page.pause(400)
    assert.deepEqual(await get('$.selection.value'), [300, 0, 0, 308, 11, 8])
    await press('Remove', '.part')
    assert.equal(await get('$.source.value.parts.length'), 2)
    await press('Remove', '.part')
    assert.equal(await get('$.source.value.parts.length'), 1)
    await press('Undo', '.notice')
    assert.equal(await get('$.source.value.parts.length'), 2)
  })

  await check('an import comes to rest beside the build, selected and in the picture', async () => {
    await run(`const file = await (await fetch('/api/designs/cottage/export.litematic')).blob()
      const list = new DataTransfer(); list.items.add(new File([file], 'cottage.litematic'))
      const input = document.querySelector('input[type=file]'); input.files = list.files; input.dispatchEvent(new Event('change'))`)
    await page.until("$.source.value.parts.length === 3 && $.selection.value?.[3] !== 308", 10)
    await page.pause(500)
    const box = await get("$.source.value.parts.find((part) => part.id === 'cottage').box")
    assert.deepEqual(await get('$.selection.value'), box)
    assert.ok(await get(`$.view.sees(${JSON.stringify(box)})`))
  })

  await check('edits whose surroundings changed are shown, marked, and kept on one click', async () => {
    await run("await $.apply('Mine', [{ op: 'set', cells: [[4, 11, 8, 'minecraft:gold_block'], [5, 11, 8, 'minecraft:air']] }])")
    await tower('tower', { params: { height: 4 } }, 'A lower tower')
    await accept()
    assert.equal(await get('$.source.value.stale.count'), 2)
    assert.ok(await get("document.querySelector('#tab-Parts').hasAttribute('data-calls')"))
    const drawn = () => get('$.view.viewport.scene.children.flatMap((c) => c.children).length')
    const plain = await drawn()
    await press('Show them')
    await page.pause(500)
    assert.deepEqual(await get('$.selection.value'), [4, 11, 8, 5, 11, 8])
    assert.ok((await drawn()) > plain, 'nothing is marked')
    await run('$.selection.value = null')
    assert.equal(await drawn(), plain, 'the marks go when he does something else')
    await press('Keep them')
    assert.equal(await get('$.source.value.stale.count'), 0)
    assert.equal(await get("document.querySelectorAll('.note').length"), 0)
  })

  await check('choosing a block with nothing selected goes on to placing it', async () => {
    await key('s')
    await run("$.selection.value = [0, 0, 0, 1, 1, 1]; $.choose('minecraft:stone')")
    assert.equal(await get('$.tool.value'), 'select')
    await run("$.selection.value = null; $.choose('minecraft:stone')")
    assert.equal(await get('$.tool.value'), 'place')
    await key('v')
  })

  await check('one can go back to the newest save point once something changed since', async () => {
    await run("await $.save('Good')")
    await settle()
    await press('History')
    const ways = () => get("document.querySelector('.history li').innerText")
    assert.doesNotMatch(await ways(), /Restore/)
    await run("await $.apply('Oops', [{ op: 'set', cells: [[-8, 0, 0, 'minecraft:stone']] }])")
    assert.match(await ways(), /Good[^]*Restore this version/)
    await press('Restore this version')
    await press('Restore', '.history')
    assert.equal(await get('$.doc.nameAt(-8, 0, 0)'), 'minecraft:air')
  })
}
