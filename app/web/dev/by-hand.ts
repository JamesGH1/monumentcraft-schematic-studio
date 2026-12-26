/** James alone with the sample cottage: looking, building, copying, and one suggestion that waited for him. */

import assert from 'node:assert/strict'
import type { Page } from './page.ts'

export async function byHand(page: Page): Promise<void> {
  const { check, click, get, key, lookAt, notice, pose, run, settle, spot } = page
  await page.open('cottage')
  await page.until('$.proposal.value')

  await check('a design opens framed from its corner', async () => {
    assert.equal(await get('$.view.viewport.rig.yaw'), -0.62)
  })

  await check('a suggestion is part of what one sees, points at and frames; not in Before', async () => {
    const chimney = '[12, 13, 5].every((n, i) => n === $.view.pick(...$.view.viewport.rig.project([12.5, 14, 5.5]))?.cell[i])'
    assert.equal(await get('$.view.review.value'), 'difference')
    assert.equal(await get('$.view.bounds.value[4]'), 13)
    assert.equal(await get(chimney), true)
    await run("$.showReview('before')")
    assert.equal(await get('$.view.bounds.value[4]'), 11)
    assert.equal(await get(chimney), false)
    await run("$.showReview('difference')")
  })

  await check('a building tool shows the design as it is, and looking at the suggestion puts it away', async () => {
    await key('b')
    assert.equal(await get('$.view.review.value'), 'before')
    await run("$.showReview('after')")
    assert.equal(await get('$.tool.value'), 'look')
  })

  await check('Space compares from either side', async () => {
    for (const [shown, other] of [['difference', 'before'], ['before', 'after']]) {
      await run(`$.showReview('${shown}')`)
      await key(' ')
      assert.equal(await get('$.view.review.value'), other)
      await run("window.dispatchEvent(new KeyboardEvent('keyup', { key: ' ' }))")
      assert.equal(await get('$.view.review.value'), shown)
    }
  })

  await check('a suggestion that changed in the last moment is refused calmly, and the camera stays', async () => {
    await run("$.showReview('after')")
    const [before, revision] = [await pose(), await get('$.proposal.value.revision')]
    await run(`const ask = $.net.request.bind($.net)
      $.net.request = async (message) => {
        $.net.request = ask
        await ask({ type: 'apply', label: 'Gold', ops: [{ op: 'set', cells: [[12, 9, 5, 'minecraft:gold_block']] }] })
        return ask(message)
      }
      await $.accept()`)
    assert.ok((await get('$.proposal.value?.revision')) > revision)
    assert.match(await get('$.notice.value.text'), /changed just before/)
    assert.equal(await get('$.notice.value.kind'), 'info')
    assert.equal(await pose(), before)
    await run('await $.accept()')
    await settle()
    assert.equal(await get('$.proposal.value'), null)
    assert.equal(await get('$.doc.nameAt(12, 9, 5)'), 'minecraft:gold_block', 'his own edit stays')
  })

  await check('undo and redo say what they took, and the latest that James made or accepted goes first', async () => {
    const chimney = () => get("$.doc.nameAt(13, 13, 6)")
    assert.match(await notice(), /^Done: Brick chimney/)
    await key('z', { ctrlKey: true })
    await settle()
    assert.match(await notice(), /^Took back: Brick chimney, warmer walls\./)
    assert.notEqual(await chimney(), 'minecraft:bricks')
    await key('z', { ctrlKey: true })
    await settle()
    assert.match(await notice(), /^Took back: Gold\./)
    await run('await $.redo(); await $.redo()')
    assert.match(await notice(), /^Brought back: Brick chimney/)
    assert.equal(await chimney(), 'minecraft:bricks')
  })

  await check('the Show everything button does just that, whatever is selected', async () => {
    await settle()
    await run("$.selection.value = [3, 1, 4, 3, 1, 4]; $.view.frame()")
    await page.pause(500)
    const whole = await pose()
    await run('$.frameSelection()')
    await page.pause(500)
    assert.equal(await pose(), whole, 'one inspected block is not dived at')
  })

  await check('going to parallel and back keeps the middle of the picture and its size', async () => {
    const before = JSON.parse(await pose()).position as number[]
    await key('o')
    await key('o')
    const after = JSON.parse(await pose()).position as number[]
    assert.ok(Math.hypot(...before.map((n, i) => n - after[i])) < 0.01, `${before} and ${after}`)
  })

  await check('placing on the cut raises it, so that the block is seen', async () => {
    await lookAt([-6, 0, 14, 10, 2, 24])
    await run("$.view.setSlice({ bottom: -2, top: 0 }); $.choose('minecraft:gold_block')")
    await click(2.5, 1, 21.5)
    assert.equal(await get('$.doc.nameAt(2, 1, 21)'), 'minecraft:gold_block')
    assert.equal(await get('$.view.slice.value.top'), 1)
  })

  await check('a click that can do nothing says why', async () => {
    await run('$.view.setSlice({ bottom: -2, top: 0 })')
    await click(2.5, 1, 21.5)
    assert.match(await get('$.notice.value.text'), /cut hides a block/)
    await run('$.view.setSlice(null)')
  })

  await check('fences join along a stroke, before the server has answered', async () => {
    await run("$.choose($.placeable.value.find(({ id }) => id === 'minecraft:oak_fence').state)")
    await page.mouse([await spot(-3.5, 1, 22.5), await spot(-0.5, 1, 22.5), await spot(1.5, 1, 22.5)])
    await settle()
    assert.match(await get('$.doc.nameAt(-1, 1, 22)'), /east=true.*west=true/)
  })

  await check('Escape in the middle of dragging a box lets go of it', async () => {
    await key('s')
    const [x, y] = await spot(-3.5, 1, 20.5)
    const pointer = (type: string, dx: number) =>
      `surface.dispatchEvent(new PointerEvent('${type}', { clientX: ${x + dx}, clientY: ${y}, pointerId: 1, pointerType: 'mouse', bubbles: true }))`
    await run(`const surface = document.querySelector('.surface'); surface.setPointerCapture = () => {}
      ${pointer('pointerdown', 0)}; ${pointer('pointermove', 30)}
      document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      ${pointer('pointermove', 60)}; ${pointer('pointerup', 60)}`)
    assert.equal(await get('$.selection.value'), null)
  })

  await check('a double click sets a copy down once', async () => {
    await run("$.selection.value = [2, 1, 21, 2, 1, 21]; $.tools.copying.start()")
    const at = await spot(5.5, 1, 21.5)
    await page.hover(...at)
    const version = await get('$.doc.version')
    await page.mouse([at])
    await page.mouse([at])
    await settle()
    assert.equal((await get('$.doc.version')) - version, 1)
  })

  await check('holding X cuts once; Alt belongs to the browser', async () => {
    await run('$.view.setSlice(null)')
    await key('x')
    for (let i = 0; i < 3; i++) await key('x', { repeat: true })
    assert.notEqual(await get('$.view.slice.value'), null)
    await key('e', { altKey: true })
    assert.notEqual(await get('$.tool.value'), 'erase')
  })

  await check('an unknown design says so, and stops asking', async () => {
    await page.goto(page.address('/d/nowhere'))
    await page.until(`/no design/.test(document.querySelector('.middle').textContent)`, 5)
  })
  await check('a design is drawn, and framed, when its textures come long after its blocks', async () => {
    // As on the very first visit, while the server still prepares them.
    await page.before(`() => { const real = window.fetch
      window.fetch = async (...asked) => {
        if (asked[0] === '/api/textures') await new Promise((done) => setTimeout(done, 1500))
        return real(...asked) } }`)
    await page.goto(page.address('/d/cottage?stats'))
    await page.until('$?.view.ready.value')
    await page.pause(500)
    assert.equal(await get('$.view.viewport.rig.yaw'), -0.62)
    assert.ok((await get('$.view.viewport.renderer.info.render.triangles')) > 1000, 'nothing is drawn')
  })
}
