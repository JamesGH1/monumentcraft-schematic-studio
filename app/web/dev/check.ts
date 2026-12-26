/**
 * Clicks through the page in a real browser and says what doesn't hold: what only shows with a real picture,
 * pointer and server. It edits the sample designs, so start from a fresh folder.
 *
 *     PROPOSE=1 uv run --no-sync python web/dev/studio.py <new folder>      prints the link
 *     node dev/check.ts <link>
 */

import { openBrowser } from './browser.ts'
import { byHand } from './by-hand.ts'
import { pageIn } from './page.ts'
import { together } from './together.ts'

const [link] = process.argv.slice(2)
const browser = await openBrowser()
const page = pageIn(browser, link)
try {
  await browser.goto(link)
  await together(page)
  await byHand(page)
} finally {
  browser.close()
}
process.exitCode = page.failed ? 1 : 0
