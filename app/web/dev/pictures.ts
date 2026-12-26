/**
 * Takes the pictures of the page that the public README shows, in plain colours of our own (plain.py):
 *
 *     PLAIN=1 uv run --no-sync python web/dev/studio.py <new folder>      prints the link
 *     node dev/pictures.ts <link> <folder for the pictures>
 *
 * Look at every one before it goes anywhere.
 */

import { join } from 'node:path'
import { openBrowser } from './browser.ts'
import { type Page, pageIn } from './page.ts'

const [link, folder] = process.argv.slice(2)
const WIDTH = 1160
const HEIGHT = 720

/** A design holding one of the library's big builds, accepted. */
async function build(page: Page, slug: string, name: string, generator: string, label: string, params = {}): Promise<void> {
  await page.ai('design_create', slug, { name })
  await page.ai('part_put', slug, { id: generator.replaceAll('_', '-'), generator, palette: generator, params, label })
  await page.open(slug)
  await page.until('$.proposal.value')
  await page.run('await $.accept()')
  await page.until('!$.proposal.value')
}

async function look(page: Page, box: string, yaw: number, pitch: number, closer = 1): Promise<void> {
  await page.run(`const rig = $.view.viewport.rig
    Object.assign(rig, rig.framing(${box}, ${yaw}, ${pitch}))
    const { forward } = rig.basis
    rig.position = rig.position.map((p, i) => p + forward[i] * rig.reach * ${1 - 1 / closer})
    rig.reach /= ${closer}
    $.view.viewport.invalidate()`)
}

const browser = await openBrowser(WIDTH, HEIGHT, 1.5)
const page = pageIn(browser, link)
/** The whole page, or only the build. */
const shoot = async (name: string, only?: 'build') => {
  await page.run("document.querySelector('.stats')?.remove(); $.notice.value = null")
  await page.pause(1500)
  // The top of the picture is empty: the camera stands above the build and looks down.
  const low = '(({ x, y, width, height }) => [x, y + 0.2 * height, width, 0.8 * height].map(Math.round))'
  const surface = `${low}(document.querySelector('.surface').getBoundingClientRect())`
  await page.screenshot(join(folder, `${name}.png`), only && (await page.get(surface)))
}
const ALL = '$.view.bounds.value'
try {
  await browser.goto(link)
  await build(page, 'rms-olympic', 'RMS Olympic', 'liner', 'RMS Olympic at one block per metre')
  await look(page, ALL, -0.62, -0.42)
  await page.ai('part_put', 'rms-olympic', { id: 'liner', params: { funnel_top: 50 }, label: 'Lower the funnels to 50 m above the keel' })
  await page.until('$.proposal.value')
  for (const view of ['after', 'difference']) {
    await page.run(`$.showReview('${view}')`)
    await look(page, ALL, -0.6, -0.45, 1.12)
    await shoot(view === 'after' ? 'page' : 'difference')
  }
  await build(page, 'railway-terminal', 'Railway terminal', 'terminal', 'Railway terminal: head house and train shed')
  await look(page, ALL, 0.7, -0.35, 1.06)
  await shoot('terminal', 'build')
  await build(page, 'void-base', 'Void base', 'void_platform', 'Void base, 201 x 201, with four reactors')
  await look(page, ALL, -0.6, -0.5, 1.25)
  await shoot('void-base', 'build')
} finally {
  console.log(browser.log.join('\n'))
  browser.close()
}
