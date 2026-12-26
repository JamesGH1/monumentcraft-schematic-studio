/** The page in a real browser as the checks use it: its insides, its mouse and keys, and an AI at the other end. */

import assert from 'node:assert/strict'
import { createConnection } from 'node:net'
import type { Browser } from './browser.ts'

const S = 'window.__studio'

export function pageIn(browser: Browser, link: string) {
  let failed = 0
  const get = (expression: string) => browser.evaluate(expression.replaceAll('$', S))
  const run = (statement: string) => browser.evaluate(`(async () => { ${statement.replaceAll('$', S)}; return 1 })()`)
  const until = (expression: string, seconds?: number) => browser.until(expression.replaceAll('$', S), seconds)
  const address = (path: string) => new URL(path, link).href
  const settle = () => browser.pause(350)
  /** Where a point of the world is in the window. */
  const spot = (x: number, y: number, z: number): Promise<[number, number]> =>
    get(`(() => { const [x, y] = $.view.viewport.rig.project([${x}, ${y}, ${z}])
      const { left, top } = document.querySelector('.surface').getBoundingClientRect(); return [x + left, y + top] })()`)

  return {
    ...browser,
    get,
    run,
    until,
    address,
    settle,
    spot,
    get failed() {
      return failed
    },
    async check(promise: string, body: () => Promise<void>): Promise<void> {
      try {
        await body()
        console.log(`ok    ${promise}`)
      } catch (error) {
        failed++
        console.log(`FAILS ${promise}\n      ${(error as Error).message.replaceAll('\n', '\n      ')}`)
      }
    },
    async open(design: string): Promise<void> {
      await browser.goto(address(`/d/${design}?stats`))
      await until('$?.view.ready.value && $.placeable.value.length > 0')
      await browser.pause(800)
    },
    key: (name: string, more = {}) =>
      run(`document.activeElement.dispatchEvent(new KeyboardEvent('keydown', ${JSON.stringify({ key: name, bubbles: true, ...more })}))`),
    async click(...at: [number, number, number]): Promise<void> {
      await browser.mouse([await spot(...at)])
      await settle()
    },
    /** A real click on the button with this name. */
    async press(name: string, within = 'body'): Promise<void> {
      const at = await get(`(() => {
        const named = (b) => b.textContent.trim() === ${JSON.stringify(name)} || b.ariaLabel === ${JSON.stringify(name)}
        const found = [...document.querySelectorAll('${within} button')].find((b) => named(b) && b.checkVisibility())
        found?.scrollIntoView({ block: 'nearest' })
        const box = found?.getBoundingClientRect()
        return box && [box.x + box.width / 2, box.y + box.height / 2] })()`)
      assert.ok(at, `there is no button “${name}”`)
      await browser.mouse([at])
      await settle()
    },
    notice: (): Promise<string> => get(`$.notice.value?.text ?? ''`),
    pose: (): Promise<string> => get('JSON.stringify($.view.viewport.rig.pose)'),
    async lookAt(box: number[]): Promise<void> {
      await run(`Object.assign($.view.viewport.rig, $.view.viewport.rig.framing(${JSON.stringify(box)}, -0.5, -0.8)); $.view.viewport.invalidate()`)
      await settle()
    },
    /** What an AI does, through its own door. */
    async ai(tool: string, design: string, args: object): Promise<string> {
      const ask = () => askSocket(link, { tool, args, design, actor: 'ai:claude-code-00c4' })
      let answer = await ask()
      // It hears first what became of its last suggestion.
      if (/news first/.test(answer.error ?? '')) answer = await ask()
      assert.ok(!answer.error, `${tool}: ${answer.error}`)
      await settle()
      return answer.text!
    },
  }
}

export type Page = ReturnType<typeof pageIn>

/** One line of JSON each way, over the socket of the studio that `studio.py` started on the link's port. */
function askSocket(link: string, request: object): Promise<{ text?: string; error?: string }> {
  return new Promise((done, fail) => {
    const socket = createConnection(`/run/user/${process.getuid!()}/studio-dev-${new URL(link).port}.sock`)
    let answer = ''
    socket.on('data', (data) => (answer += data))
    socket.on('error', fail)
    socket.on('end', () => done(JSON.parse(answer)))
    socket.write(`${JSON.stringify(request)}\n`)
  })
}
