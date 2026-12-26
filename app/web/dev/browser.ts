/**
 * A real Firefox on the real graphics chip, on a private virtual screen: nothing shows up on anyone's desktop.
 * It is driven over WebDriver BiDi. Everything runs in capped scopes and is stopped by `close`.
 */

import { spawn, spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

type Json = Record<string, any>

const PORT = 9437
const DISPLAY = 'studio-web'
const UNITS = ['studio-web-firefox', 'studio-web-screen']
const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms))

function start(unit: string, memory: string, command: string[], environment: Record<string, string> = {}): void {
  const scope = ['--user', '--scope', '-q', `--unit=${unit}`, '-p', `MemoryMax=${memory}`]
  spawn('systemd-run', [...scope, ...command], { stdio: 'ignore', env: { ...process.env, ...environment } })
}

const stop = () => spawnSync('systemctl', ['--user', 'stop', ...UNITS.map((unit) => `${unit}.scope`)], { stdio: 'ignore' })

/** `sharp` is how many real pixels each side of a page's pixel gets. */
export async function openBrowser(width = 1280, height = 800, sharp = 1) {
  stop()
  const profile = mkdtempSync(join(tmpdir(), 'studio-web-'))
  start(UNITS[1], '700M', [
    ...['kwin_wayland', '--virtual', '--socket', DISPLAY, '--no-lockscreen'],
    ...['--width', String(width + 200), '--height', String(height + 200)],
  ])
  await sleep(1500)
  start(
    UNITS[0],
    '2500M',
    ['firefox', '--profile', profile, '--no-remote', '--remote-debugging-port', String(PORT), '--kiosk', 'about:blank'],
    { WAYLAND_DISPLAY: DISPLAY, MOZ_ENABLE_WAYLAND: '1', DISPLAY: '' },
  )
  const socket = await connect()
  let requests = 0
  const waiting = new Map<number, { done: (result: Json) => void; fail: (error: Error) => void }>()
  const log: string[] = []
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data as string) as Json
    if (message['method'] === 'log.entryAdded') log.push(`[${message['params'].level}] ${message['params'].text}`)
    const asked = waiting.get(message['id'])
    if (!asked) return
    waiting.delete(message['id'])
    if (message['type'] === 'error') asked.fail(new Error(`${message['error']}: ${message['message']}`))
    else asked.done(message['result'])
  }
  const send = (method: string, params: Json = {}) =>
    new Promise<Json>((done, fail) => {
      waiting.set(++requests, { done, fail })
      socket.send(JSON.stringify({ id: requests, method, params }))
    })
  await send('session.new', { capabilities: {} })
  await send('session.subscribe', { events: ['log.entryAdded'] })
  const { contexts } = await send('browsingContext.getTree')
  const context = contexts[0].context as string
  const act = (id: string, type: string, actions: Json[], more: Json = {}) =>
    send('input.performActions', { context, actions: [{ type, id, ...more, actions }] })

  const browser = {
    log,
    resize: (w: number, h: number) =>
      send('browsingContext.setViewport', { context, viewport: { width: w, height: h }, devicePixelRatio: sharp }),
    goto: (url: string) => send('browsingContext.navigate', { context, url, wait: 'complete' }),
    /** Run a function in every page from now on, before its own scripts. */
    before: (code: string) => send('script.addPreloadScript', { functionDeclaration: code }),
    /** The value of an expression in the page, which may be a promise. */
    async evaluate(expression: string): Promise<any> {
      const answer = await send('script.evaluate', {
        expression: `(async () => JSON.stringify(await (${expression})) ?? 'null')()`,
        target: { context },
        awaitPromise: true,
        resultOwnership: 'none',
      })
      if (answer['type'] === 'exception') throw new Error(`${expression}\n${answer['exceptionDetails'].text}`)
      return JSON.parse(answer['result'].value)
    },
    async until(expression: string, seconds = 60): Promise<void> {
      for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(100)) {
        if (await browser.evaluate(expression)) return
      }
      throw new Error(`Still not true after ${seconds} s: ${expression}\n${log.join('\n')}`)
    },
    /** Of the whole page, or of the box `[x, y, width, height]` in it. */
    async screenshot(file: string, box?: [number, number, number, number]): Promise<void> {
      const [x, y, width, height] = box ?? []
      const clip = box ? { clip: { type: 'box', x, y, width, height } } : {}
      const { data } = await send('browsingContext.captureScreenshot', { context, ...clip })
      writeFileSync(file, Buffer.from(data as string, 'base64'))
    },
    /** Press at the first point, move through the others, let go at the last. */
    async mouse(points: [number, number][], button = 0): Promise<void> {
      const to = ([x, y]: [number, number], duration = 0) => ({ type: 'pointerMove', x: Math.round(x), y: Math.round(y), duration })
      await act('mouse', 'pointer', [
        to(points[0]),
        { type: 'pause', duration: 40 },
        { type: 'pointerDown', button },
        ...points.slice(1).map((point) => to(point, 60)),
        { type: 'pause', duration: 30 },
        { type: 'pointerUp', button },
      ], { parameters: { pointerType: 'mouse' } })
    },
    hover: (x: number, y: number) =>
      act('mouse', 'pointer', [{ type: 'pointerMove', x: Math.round(x), y: Math.round(y) }], { parameters: { pointerType: 'mouse' } }),
    wheel: (x: number, y: number, deltaY: number) =>
      act('wheel', 'wheel', [{ type: 'scroll', x: Math.round(x), y: Math.round(y), deltaX: 0, deltaY }]),
    /** Keys pressed together: held in order, let go in reverse. */
    keys: (...keys: string[]) =>
      act('keyboard', 'key', [
        ...keys.map((value) => ({ type: 'keyDown', value })),
        ...keys.toReversed().map((value) => ({ type: 'keyUp', value })),
      ]),
    pause: sleep,
    close(): void {
      socket.close()
      stop()
      rmSync(profile, { recursive: true, force: true })
    },
  }
  await browser.resize(width, height)
  return browser
}

async function connect(): Promise<WebSocket> {
  for (let tries = 0; tries < 80; tries++) {
    await sleep(250)
    const socket = new WebSocket(`ws://127.0.0.1:${PORT}/session`)
    const open = await new Promise<boolean>((done) => {
      socket.onopen = () => done(true)
      socket.onerror = () => done(false)
    })
    if (open) return socket
  }
  stop()
  throw new Error('Firefox did not start.')
}

export type Browser = Awaited<ReturnType<typeof openBrowser>>
