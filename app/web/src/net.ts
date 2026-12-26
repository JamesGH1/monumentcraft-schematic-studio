/** Talking to the studio server: the REST calls, and the socket with its order of events and its comebacks. */

import { type Frame, parseFrame } from './frames.ts'
import type { BakedModel } from './palette.ts'
import type { Box, Vec3 } from './world.ts'

export interface ChangeInfo {
  version: number
  /** Who made it happen, `james` also when he accepts a suggestion; `who` is whose change it is, for people. */
  by: string
  who: string
  label: string
}

export interface ProposalInfo {
  id: string
  /** Goes up whenever what would land has changed. */
  revision: number
  who: string
  label: string
  /** Everything it holds, one by one: what its author adds while it waits joins it. */
  labels: string[]
  added: number
  removed: number
  changed: number
  box: Box | null
  /** Sections it doesn't touch any more. The others that its frame leaves out are as they were. */
  gone?: Vec3[]
  /** How many of James's hand edits it would replace or remove, and where. */
  hand: number
  hand_cells: Vec3[]
  stale: number
  /** Why it can't be built any more. */
  problem: string | null
}

export interface Part {
  id: string
  generator?: string
  import?: string
  params?: Record<string, unknown>
  at?: Vec3
  rotate?: number
  mirror?: string | null
  /** Where its blocks are, or null when it has none. */
  box: Box | null
}

export interface Source {
  parts: Part[]
  /** Hand edits that were made on something else than what the parts give there now; not all cells are listed. */
  stale: { count: number; box: Box | null; cells: [x: number, y: number, z: number, ...more: unknown[]][] }
  problems: string[]
}

export interface HistoryEntry {
  id: string
  author: string
  time: number
  message: string
}

/** The latest change an AI landed by itself, if it can still be taken back. */
export interface Undoable {
  version: number
  who: string
  label: string
}

export interface Past {
  history: HistoryEntry[]
  undoable: Undoable | null
  /** The design has changed since the newest entry. */
  unsaved: boolean
}

export interface Design extends Source, Past {
  version: number
  name: string
  states: string[]
  /** Only that there is one: what it looks like comes over the socket. */
  proposal: { id: string } | null
}

export interface DesignEntry {
  slug: string
  name: string
  changed: number
}

export interface PlaceableBlock {
  id: string
  name: string
  state: string
  group: string
  /** The properties its neighbours decide, such as the sides of a fence. */
  derived: string[]
}

export type Op =
  | { op: 'set'; cells: [number, number, number, string][] }
  | { op: 'fill'; box: Box; value: string; where: 'all' | 'air' | 'solid' | 'walls' | 'shell' }
  | { op: 'replace'; box: Box | null; from: string[]; to: string }
  | { op: 'copy'; box: Box; to: Vec3; rotate: number; mirror: 'x' | 'z' | null; air: boolean }
  | { op: 'clear_edits'; box: Box }
  | { op: 'keep_edits'; box: Box | null }
  | { op: 'part_remove'; id: string }

export type Request =
  | { type: 'apply'; label: string; ops: Op[] }
  | { type: 'undo'; version?: number }
  | { type: 'redo' }
  | { type: 'accept'; proposal: string; revision: number }
  | { type: 'reject'; proposal: string; note?: string }
  | { type: 'save'; message: string }

export interface Answer {
  /** The one that holds the change that was asked for. */
  version?: number
  /** What an undo took back or a redo brought back: the label of that change. */
  took_back?: string
  /** What was left alone because somebody changed it later: so many blocks, and entries like `parts tower`. */
  kept?: number
  kept_entries?: string[]
  /** The save point that was made, or null when there was nothing to save. */
  commit?: string | null
}

/** How a suggestion came to its end, and whose it was. */
export interface Closed {
  outcome: string
  who: string
}

export interface Handlers {
  /** Everything from the start: on opening, and again after the connection was lost. */
  load(design: Design, blocks: Frame): Promise<void>
  states(first: number, names: string[]): Promise<void>
  change(info: ChangeInfo, blocks: Frame): void
  proposal(info: ProposalInfo | null, changed: Frame | null): void
  closed(end: Closed): void
  source(source: Source): void
  history(past: Past): void
  online(online: boolean): void
  failed(message: string): void
  /** The design can't be loaded, and why. Unless that is `final`, we go on trying. */
  shut(reason: string, final: boolean): void
}

/** What the server said no to, in words made for people. */
export class Refusal extends Error {
  readonly status: number

  constructor(message: string, status = 0) {
    super(message)
    this.status = status
  }
}

async function call(path: string, body?: unknown): Promise<Response> {
  const response = await fetch(
    path,
    body === undefined
      ? {}
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
  )
  if (!response.ok) throw await refusalOf(response)
  return response
}

async function refusalOf(response: Response): Promise<Refusal> {
  const text = await response.text()
  let reason = text || `The studio server answered ${response.status}.`
  try {
    reason = String(JSON.parse(text).error)
  } catch {
    // Not every answer is JSON, and the text itself will do.
  }
  return new Refusal(asSentence(reason), response.status)
}

const asSentence = (text: string) => text[0].toUpperCase() + text.slice(1) + (/[.!?…]$/.test(text) ? '' : '.')

const at = (slug: string) => `/api/designs/${encodeURIComponent(slug)}`

export const listDesigns = async (): Promise<DesignEntry[]> => (await call('/api/designs')).json()
export const createDesign = async (name: string): Promise<{ slug: string }> =>
  (await call('/api/designs', { name })).json()
export const getTextures = async (): Promise<Uint8Array<ArrayBuffer>> =>
  new Uint8Array(await (await call('/api/textures')).arrayBuffer())
export const getPlaceable = async (): Promise<PlaceableBlock[]> => (await call('/api/palette-blocks')).json()
/** One baked model per state, in the same order. */
export const getModels = async (states: string[]): Promise<BakedModel[]> => (await call('/api/models', states)).json()

export async function exportDesign(slug: string): Promise<{ name: string; file: Blob }> {
  const response = await call(`${at(slug)}/export.litematic`)
  const name = /filename="?([^";]+)/.exec(response.headers.get('Content-Disposition') ?? '')?.[1]
  return { name: name ?? `${slug}.litematic`, file: await response.blob() }
}

/** Go back to an old version, as a new change. */
export const restoreVersion = async (slug: string, commit: string): Promise<{ version: number }> =>
  (await call(`${at(slug)}/restore`, { commit })).json()

/** Brings a file in as a part. `warnings` say what of it could not be taken over as it was. */
export async function importDesign(slug: string, file: File): Promise<{ part: string; warnings: string[] }> {
  const path = `${at(slug)}/import?name=${encodeURIComponent(file.name)}`
  const response = await fetch(path, { method: 'POST', body: file })
  if (!response.ok) throw await refusalOf(response)
  return response.json()
}

type Message = Record<string, unknown> & { type?: string; re?: number }

const RETRY_SECONDS = [0.3, 1, 2, 5]
/** Answers that stay the same however often one asks: not let in, and no such design. */
const FINAL = new Set([401, 403, 404])

export class Connection {
  readonly #slug: string
  readonly #handlers: Handlers
  readonly #asked = new Map<number, { resolve: (answer: Answer) => void; reject: (reason: Error) => void }>()
  #socket: WebSocket | null = null
  #requests = 0
  #failures = 0
  /** Everything the server says is handled one after the other, in the order it was said. */
  #queue: Promise<void> = Promise.resolve()
  #announced: Message | null = null
  #version = -1

  constructor(slug: string, handlers: Handlers) {
    this.#slug = slug
    this.#handlers = handlers
    this.#connect()
  }

  request(message: Request): Promise<Answer> {
    const socket = this.#socket
    if (socket?.readyState !== WebSocket.OPEN) {
      return Promise.reject(new Refusal('Not connected to the studio. Nothing was changed.'))
    }
    const id = ++this.#requests
    return new Promise((resolve, reject) => {
      this.#asked.set(id, { resolve, reject })
      socket.send(JSON.stringify({ id, ...message }))
    })
  }

  #connect(): void {
    const socket = new WebSocket(`${location.origin.replace(/^http/, 'ws')}/ws/${encodeURIComponent(this.#slug)}`)
    socket.binaryType = 'arraybuffer'
    let loaded = false
    this.#socket = socket
    this.#announced = null
    socket.onopen = () => {
      this.#later(async () => {
        try {
          await this.#load()
        } catch {
          return socket.close()
        }
        loaded = true
        this.#failures = 0
        this.#handlers.online(true)
      })
    }
    socket.onmessage = ({ data }: MessageEvent<string | ArrayBuffer>) => {
      this.#later(() => this.#hear(typeof data === 'string' ? (JSON.parse(data) as Message) : parseFrame(data)))
    }
    socket.onclose = () => {
      for (const { reject } of this.#asked.values()) {
        reject(new Refusal('The connection to the studio was lost. Your last change may not have been saved.'))
      }
      this.#asked.clear()
      this.#handlers.online(false)
      this.#later(async () => {
        const refusal = loaded ? null : await this.#whyNot()
        const final = refusal !== null && FINAL.has(refusal.status)
        if (refusal) this.#handlers.shut(refusal.message, final)
        if (final) return
        const wait = RETRY_SECONDS[Math.min(this.#failures++, RETRY_SECONDS.length - 1)]
        setTimeout(() => this.#connect(), wait * 1000)
      })
    }
  }

  /** A socket that is refused says nothing about why; the same question as a plain request does. */
  async #whyNot(): Promise<Refusal | null> {
    try {
      await call(at(this.#slug))
    } catch (error) {
      if (error instanceof Refusal) return error
    }
    return null
  }

  #later(work: () => Promise<void> | void): void {
    this.#queue = this.#queue.then(work).catch((error: Error) => this.#handlers.failed(error.message))
  }

  async #load(): Promise<void> {
    const [design, blocks] = await Promise.all([
      call(at(this.#slug)).then((r) => r.json() as Promise<Design>),
      call(`${at(this.#slug)}/blocks`).then(async (r) => parseFrame(await r.arrayBuffer())),
    ])
    // The blocks may be newer than the names that came with them.
    const names = blocks.version > design.version ? await call(at(this.#slug)).then((r) => r.json()) : design
    this.#version = blocks.version
    await this.#handlers.load(names, blocks)
  }

  async #hear(message: Message | Frame): Promise<void> {
    if ('sections' in message) return this.#frame(message as Frame)
    if (message.re !== undefined) return this.#answer(message)
    if (message['states_added']) {
      await this.#handlers.states(message['states_from'] as number, message['states_added'] as string[])
    }
    switch (message.type) {
      case 'change':
        this.#announced = message
        break
      case 'proposal':
        if (message['proposal'] === null) this.#handlers.proposal(null, null)
        else this.#announced = message
        break
      case 'closed':
        this.#handlers.closed(message as unknown as Closed)
        break
      case 'parts':
        this.#handlers.source(message as unknown as Source)
        break
      case 'history':
        this.#handlers.history(message as unknown as Past)
        break
      case 'resync':
        await this.#load()
        break
    }
  }

  async #frame(frame: Frame): Promise<void> {
    const news = this.#announced
    this.#announced = null
    if (news === null) return
    if (frame.kind === 'SSP1') {
      this.#handlers.proposal(news['proposal'] as ProposalInfo, frame)
      return
    }
    if (frame.version <= this.#version) return
    this.#version = frame.version
    this.#handlers.change(news as unknown as ChangeInfo, frame)
  }

  #answer(message: Message): void {
    const asked = this.#asked.get(message.re!)
    this.#asked.delete(message.re!)
    if (message['ok']) asked?.resolve(message as Answer)
    else asked?.reject(new Refusal(asSentence(String(message['error'] ?? 'the studio refused this change'))))
  }
}
