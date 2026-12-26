/** `node dev/bench.ts <one-time link> [design …] [--runs n]`: the page's own benchmark, in a real browser. */

import { parseArgs } from 'node:util'
import { openBrowser } from './browser.ts'

const { positionals, values } = parseArgs({ allowPositionals: true, options: { runs: { type: 'string', default: '3' } } })
const [link, ...designs] = positionals
const browser = await openBrowser()
try {
  await browser.goto(link)
  for (const design of designs) {
    for (let run = 0; run < Number(values.runs); run++) {
      await browser.goto(new URL(`/d/${design}?bench`, link).href)
      await browser.until('window.__bench !== undefined', 120)
      console.log(JSON.stringify(await browser.evaluate('window.__bench')))
    }
  }
  if (browser.log.length) console.error(browser.log.join('\n'))
} finally {
  browser.close()
}
