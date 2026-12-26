/** An open design: joins the connection, the blocks, the picture and the tools, and is what the panels talk to. */

import type { Controls } from './controls.ts'
import { Doc, type Patch, type PendingEdit } from './doc.ts'
import { type Frame, patched } from './frames.ts'
import {
  type Answer,
  type ChangeInfo,
  type Closed,
  Connection,
  type Design,
  getModels,
  getTextures,
  type HistoryEntry,
  type Op,
  type Past,
  type PlaceableBlock,
  type ProposalInfo,
  type Request,
  restoreVersion,
  type Source,
  type Undoable,
} from './net.ts'
import { ACCENT, BoxMarker, HoverMarker } from './overlay.ts'
import type { Hit } from './pick.ts'
import type { ReviewView } from './review.ts'
import { Signal } from './signal.ts'
import { idOfState, readableId, valueOf } from './states.ts'
import { leftAlone } from './text.ts'
import { patchBox, sameIn, sectionsOf, volumeOf, type Where } from './tools/edits.ts'
import { BUILDS, type ToolName, Tools } from './tools/tools.ts'
import { View, type ViewName } from './view.ts'
import type { Box, Section, Vec3 } from './world.ts'

const RECENT_BLOCKS = 12
/** Beyond this many cells the page waits for the server instead of drawing its own guess. */
const MOST_GUESSED = 2_000_000
const HUMAN = 'james'
/** What stands in for a marked cell that is empty. */
const STAND_IN = 'minecraft:stone'

export interface Notice {
  text: string
  kind: 'info' | 'problem'
  /** Something to do about it. */
  action?: { label: string; run: () => void } | undefined
}

/** More than a passing notice: stays until it is closed. */
export interface Report {
  title: string
  lines: string[]
}

export class Editor {
  readonly slug: string
  readonly view: View
  readonly controls: Controls
  readonly tools: Tools
  readonly doc = new Doc(getModels)
  readonly net: Connection

  readonly tool = new Signal<ToolName>('look')
  /** The state the place and paint tools use. */
  readonly block = new Signal('minecraft:stone')
  readonly recent = new Signal<string[]>(['minecraft:stone'])
  readonly placeable = new Signal<PlaceableBlock[]>([])
  readonly hover = new Signal<Hit | null>(null)
  readonly selection = new Signal<Box | null>(null)
  readonly name = new Signal('')
  readonly source = new Signal<Source | null>(null)
  readonly history = new Signal<HistoryEntry[]>([])
  /** The design is no longer as the newest entry of its history has it. */
  readonly movedOn = new Signal(false)
  readonly undoable = new Signal<Undoable | null>(null)
  readonly proposal = new Signal<ProposalInfo | null>(null)
  /** The suggestion came while James was at work, somewhere he isn't looking. */
  readonly elsewhere = new Signal(false)
  /** The side panel is open where it lies over the picture, in a narrow window. */
  readonly panel = new Signal(false)
  readonly online = new Signal(true)
  /** Requests the server hasn't answered yet. */
  readonly busy = new Signal(0)
  readonly notice = new Signal<Notice | null>(null)
  readonly report = new Signal<Report | null>(null)
  /** Why there is nothing to see. */
  readonly trouble = new Signal<string | null>(null)

  readonly #derived = new Map<string, string[]>()
  readonly #hoverMark = new HoverMarker()
  readonly #selectionMark = new BoxMarker(ACCENT, 0.08)
  #textures: Promise<void> | null = null
  /** The suggestion we last showed, also across a lost connection. */
  #seen: { id: string; view: ReviewView } | null = null
  /** The sections it touches, as it would leave them. */
  #after = new Map<number, Section>()
  /** A part to show as soon as we hear where it is. */
  #awaited: string | null = null

  constructor(slug: string, canvas: HTMLCanvasElement, surface: HTMLElement) {
    this.slug = slug
    this.view = new View(this.doc, canvas)
    this.view.viewport.scene.add(this.#hoverMark.group, this.#selectionMark.group)
    this.tools = new Tools(this)
    this.controls = this.view.listen(surface, this.tools)
    this.view.onMove = () => this.tools.refresh()
    this.view.viewport.onLost = () => {
      this.trouble.value = 'The graphics card stopped for a moment. The picture comes back by itself; if not, load the page again.'
    }

    this.hover.on((hit) => {
      this.#hoverMark.show(hit, this.tool.value === 'place')
      this.view.viewport.invalidate()
    })
    this.selection.on((box) => {
      this.#selectionMark.show(box)
      this.#unmark()
      this.view.viewport.invalidate()
    })
    this.tool.on(() => this.#unmark())
    this.placeable.on((blocks) => {
      for (const { id, derived } of blocks) if (derived?.length) this.#derived.set(id, derived)
    })
    // Ahead of the design; if it fails, `#load` tries again and says why.
    this.#getTextures().catch(() => {})
    this.net = new Connection(slug, {
      load: (design, blocks) => this.#load(design, blocks),
      states: (first, names) => this.doc.learn(first, names),
      change: (info, frame) => this.#changed(info, frame),
      proposal: (info, changed) => this.#propose(info, changed),
      closed: (end) => this.#closed(end),
      source: (source) => this.#learnParts(source),
      history: (past) => this.#remember(past),
      online: (online) => {
        this.online.value = online
        if (online) this.trouble.value = null
      },
      failed: (message) => this.complain(message),
      shut: (reason, final) => {
        if (final || !this.view.ready.value) this.trouble.value = reason
      },
    })
  }

  // what comes from the server

  #getTextures(): Promise<void> {
    this.#textures ??= getTextures().then(
      (pixels) => this.view.setTextures(pixels),
      (error) => {
        this.#textures = null
        throw error
      },
    )
    return this.#textures
  }

  async #load(design: Design, blocks: Frame): Promise<void> {
    const waited = this.proposal.value
    if (waited && waited.id !== design.proposal?.id) this.say(`${waited.who}’s suggestion doesn’t wait any more.`)
    this.#propose(null, null)
    this.name.value = design.name
    this.source.value = design
    this.#remember(design)
    await Promise.all([this.#getTextures(), this.doc.load(blocks.version, design.states, blocks.sections)])
    this.view.open()
  }

  #learnParts(source: Source): void {
    this.source.value = source
    this.#unmark()
    if (this.#awaited) this.showPart(this.#awaited)
  }

  /** What James does himself is told where he asks for it. */
  #changed({ version, by, who, label }: ChangeInfo, frame: Frame): void {
    this.view.bringIn(() => this.doc.receive(frame.version, frame.sections))
    this.movedOn.value = true
    if (by === HUMAN) return
    const undone = /^Undo: (.*)/.exec(label)?.[1]
    if (undone) this.say(`${who} took back: ${undone}.`)
    else this.say(`${who}: ${label}.`, this.#undoing(version))
  }

  #remember({ history, undoable, unsaved }: Past): void {
    this.undoable.value = undoable
    this.movedOn.value = unsaved
    this.history.value = history
  }

  #undoing = (version: number | undefined, label = 'Undo'): Notice['action'] =>
    version === undefined ? undefined : { label, run: () => void this.undo(version) }

  /** A suggestion as it is now, with the sections that changed since we last heard of it. */
  #propose(info: ProposalInfo | null, changed: Frame | null): void {
    const held = info !== null && this.proposal.value?.id === info.id ? this.#after : new Map()
    this.#after = info ? patched(held, changed!.sections, info.gone) : new Map()
    this.proposal.value = info
    if (info === null) {
      this.elsewhere.value = false
      return this.view.propose(null, 'before')
    }
    const isNew = this.#seen?.id !== info.id
    const nothingYet = this.view.bounds.value === null
    // A new one shows itself, unless James is in the middle of building; a new revision keeps his choice.
    const fresh: ReviewView = this.#atWork ? 'before' : this.doc.bounds === null ? 'after' : 'difference'
    this.#seen = { id: info.id, view: isNew ? fresh : this.#seen!.view }
    const { box, added, removed, hand_cells: hand } = info
    this.view.propose({ after: this.#after, box, added, removed, hand }, this.#seen.view)
    if (!isNew || box === null) return
    if (this.#atWork || this.controls.dragging) this.elsewhere.value = !this.view.sees(box)
    else if (nothingYet || !this.view.ready.value) this.view.frame()
    else if (!this.view.sees(box)) this.view.reveal(box)
  }

  /** Has James something in his hands? */
  get #atWork(): boolean {
    return BUILDS.has(this.tool.value) || this.tools.copying.active || this.tools.corner.value !== null
  }

  /** What James decided himself he knows. */
  #closed({ outcome, who }: Closed): void {
    if (outcome === 'withdrawn') this.say(`${who} withdrew its suggestion.`)
  }

  // looking

  /** One inspected block doesn't count: the camera would dive at it. */
  get #ofInterest(): Box | undefined {
    const box = this.selection.value
    return box && volumeOf(box) > 1 ? box : undefined
  }

  frameSelection(): void {
    this.view.frame(this.#ofInterest)
  }

  lookFrom(side: ViewName): void {
    this.view.frame(this.#ofInterest, side)
  }

  /** Tools that build change the design as it is, so with one in hand that is what one sees. */
  showReview(view: ReviewView): void {
    if (view !== 'before' && BUILDS.has(this.tool.value)) this.tool.value = 'look'
    if (this.#seen) this.#seen.view = view
    this.view.showReview(view)
  }

  /** Where the suggestion is: in Before there would be nothing to see there. */
  showSuggestion(): void {
    const box = this.proposal.value?.box
    if (!box) return
    this.elsewhere.value = false
    this.panel.value = false
    if (this.view.review.value === 'before') this.showReview('difference')
    this.view.reveal(box)
  }

  /** Select a part and go there, now or when we hear where it is. */
  showPart(id: string): void {
    const box = this.source.value?.parts.find((part) => part.id === id)?.box
    this.#awaited = box ? null : id
    if (box) this.#showBox(box)
  }

  #showBox(box: Box): void {
    this.panel.value = false
    this.selection.value = box
    this.view.reveal(box)
  }

  /** The hand edits whose surroundings changed: selected, in the picture and marked, until he does something else. */
  async showStale(): Promise<void> {
    const { box, cells } = this.source.value!.stale
    if (!box) return
    await this.doc.prepare([STAND_IN])
    this.beginEdit()
    this.#showBox(box)
    const marked = cells.map(([x, y, z]) => ({ cell: [x, y, z] as Vec3, id: this.doc.idAt([x, y, z]) || this.doc.idOf(STAND_IN) }))
    this.view.mark(sectionsOf(marked))
  }

  #unmark(): void {
    this.view.mark(new Map())
  }

  // changing

  nameOf(state: string): string {
    const id = idOfState(state)
    return this.placeable.value.find((block) => block.id === id)?.name ?? readableId(id)
  }

  /** The properties of a block that its neighbours decide. */
  derivedOf(id: string): readonly string[] {
    return this.#derived.get(id) ?? []
  }

  /** What to send for a state: what the neighbours decide is left out, so that the server fits it in. */
  valueOf(state: string): string {
    return valueOf(state, this.derivedOf(idOfState(state)))
  }

  choose(state: string): void {
    this.block.value = state
    this.recent.value = [state, ...this.recent.value.filter((other) => other !== state)].slice(0, RECENT_BLOCKS)
    // To paint with, or to fill a selection with; otherwise to place.
    const fills = this.tool.value === 'select' && this.selection.value !== null
    if (this.tool.value !== 'paint' && !fills) this.tool.value = 'place'
  }

  /** Send operations to the server, with our own drawing of them on screen until it has answered. */
  async apply(label: string, ops: Op[], drawn: PendingEdit[] = []): Promise<Answer | null> {
    this.#unmark()
    const answer = await this.#ask({ type: 'apply', label, ops })
    for (const edit of drawn) {
      if (answer) this.doc.settle(edit, answer.version ?? this.doc.version)
      else this.doc.withdraw(edit)
    }
    return answer
  }

  async #ask(request: Request): Promise<Answer | null> {
    this.busy.value++
    try {
      return await this.net.request(request)
    } catch (error) {
      this.complain((error as Error).message)
      return null
    } finally {
      this.busy.value--
    }
  }

  /** Edits are made to the design as it is, so stop looking at what a suggestion would make of it. */
  beginEdit(): void {
    if (this.view.review.value !== 'before') this.showReview('before')
  }

  drawPatch(patch: Patch): PendingEdit {
    this.beginEdit()
    const edit = this.doc.edit(patch)
    this.view.publish()
    return edit
  }

  /**
   * Edits go into the design, so what one sees in the box must be that. Otherwise this shows it, says so, and
   * nothing should be done yet.
   */
  #seesDesign(box: Box): boolean {
    if (sameIn(box, this.view.sections, this.doc.view)) return true
    this.showReview('before')
    this.say('What you saw there is only a suggestion, so nothing was changed. This is the design as it is.')
    return false
  }

  async fill(box: Box, state: string, where: Where, label: string): Promise<void> {
    if (!this.#seesDesign(box)) return
    await this.doc.prepare([state])
    const guessed = volumeOf(box) <= MOST_GUESSED
    const drawn = guessed ? [this.drawPatch(patchBox(box, this.doc.idOf(state), where, this.doc.view))] : []
    await this.apply(label, [{ op: 'fill', box, value: this.valueOf(state), where }], drawn)
  }

  async replace(box: Box, from: string, to: string, label: string): Promise<void> {
    if (this.#seesDesign(box)) await this.apply(label, [{ op: 'replace', box, from: [from], to }])
  }

  /** Take away the hand edits in a box, so that the parts show again. */
  async clearEdits(box: Box): Promise<void> {
    if (this.#seesDesign(box)) await this.apply('Show the part again', [{ op: 'clear_edits', box }])
  }

  /** The hand edits that something changed under are fine as they are. */
  async keepStale(): Promise<void> {
    const answer = await this.apply('Keep hand edits as they are', [{ op: 'keep_edits', box: null }])
    if (answer) this.say('Your edits stay as they are.')
  }

  async removePart(id: string): Promise<void> {
    this.beginEdit()
    const answer = await this.apply(`Remove ${id}`, [{ op: 'part_remove', id }])
    this.panel.value = false
    if (answer) this.say(`“${id}” is removed.`, this.#undoing(answer.version))
  }

  /** Take back the latest thing James did or accepted, or one given change. */
  async undo(version?: number): Promise<void> {
    await this.#step({ type: 'undo', ...(version !== undefined && { version }) }, 'Took back')
  }

  async redo(): Promise<void> {
    await this.#step({ type: 'redo' }, 'Brought back')
  }

  async #step(request: Request, done: string): Promise<void> {
    this.beginEdit()
    this.#unmark()
    this.panel.value = false
    const before = this.doc.version
    this.busy.value++
    try {
      const { version, took_back: what, kept, kept_entries: entries } = await this.net.request(request)
      const left = leftAlone(kept, entries)
      if (version === before) this.say(`${done} nothing of “${what}”. ${left}`.trim())
      else this.say(`${done}: ${what}. ${left}`.trim())
    } catch (error) {
      const { message } = error as Error
      const other = this.undoable.value
      if (!/nothing to (un|re)do/.test(message)) this.complain(message)
      else if (request.type === 'redo') this.say('There is nothing to bring back.')
      else if (!other) this.say('You have nothing to undo.')
      else {
        const text = `You have nothing of your own to undo. The latest change is by ${other.who}: ${other.label}.`
        this.say(text, this.#undoing(other.version, 'Undo that'))
      }
    } finally {
      this.busy.value--
    }
  }

  async save(message: string): Promise<void> {
    const answer = await this.#ask({ type: 'save', message })
    if (answer) this.say(answer.commit ? 'Save point made.' : 'Nothing has changed since the last save point.')
  }

  async restore({ id, message }: HistoryEntry): Promise<void> {
    this.beginEdit()
    this.busy.value++
    try {
      const before = this.doc.version
      const { version } = await restoreVersion(this.slug, id)
      const text = `The design is as it was at “${message.split('\n')[0]}”.`
      this.say(text, version > before ? this.#undoing(version) : undefined)
    } catch (error) {
      this.complain((error as Error).message)
    } finally {
      this.busy.value--
    }
  }

  async accept(): Promise<void> {
    const shown = this.proposal.value
    if (!shown) return
    this.busy.value++
    try {
      const answer = await this.net.request({ type: 'accept', proposal: shown.id, revision: shown.revision })
      this.say(`Done: ${shown.label}. ${leftAlone(answer.kept, answer.kept_entries)}`.trim(), this.#undoing(answer.version))
    } catch (error) {
      const now = this.proposal.value
      if (now?.id !== shown.id || now.revision === shown.revision) return this.complain((error as Error).message)
      this.showReview('difference')
      this.say('The suggestion changed just before you accepted it, so nothing was done yet. This is how it is now.')
    } finally {
      this.busy.value--
    }
  }

  async reject(note: string): Promise<void> {
    const shown = this.proposal.value
    if (shown) await this.#ask({ type: 'reject', proposal: shown.id, note })
  }

  // telling

  say(text: string, action?: Notice['action']): void {
    this.notice.value = { text, kind: 'info', action }
  }

  complain(text: string): void {
    this.panel.value = false
    this.notice.value = { text, kind: 'problem' }
  }
}
