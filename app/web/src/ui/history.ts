/** Who did what and when, and the ways back: undo for the latest change of an AI, restore for older versions. */

import type { Editor } from '../editor.ts'
import { ago, exactly } from '../text.ts'
import { asking } from './asking.ts'
import { h } from './dom.ts'

export function historyPage(editor: Editor): HTMLElement {
  const list = h('ol', { class: 'scroll history' })
  const show = () => {
    const entries = editor.history.value
    const latest = editor.undoable.value
    const undoable = latest && entries.find(({ message, author }) => isAI(author) && titleOf(message) === latest.label)
    list.replaceChildren(
      ...entries.map((entry, i) => {
        const ways = h('div', { class: 'ways' })
        if (entry === undoable) {
          ways.append(h('button', { type: 'button', class: 'button small', onclick: () => void editor.undo(latest!.version) }, 'Undo'))
        }
        if (i > 0 || editor.movedOn.value) {
          const question = 'Bring the whole design back to this? You can undo it.'
          ways.append(asking({ label: 'Restore this version', question, yes: 'Restore', run: () => editor.restore(entry) }))
        }
        return h(
          'li',
          {},
          h('strong', { title: titleOf(entry.message) }, titleOf(entry.message)),
          h('span', { class: 'dim', title: exactly(entry.time) }, `${nameOf(entry.author)} · ${ago(entry.time)}`),
          ways,
        )
      }),
    )
    if (entries.length === 0) list.replaceChildren(h('li', { class: 'dim' }, 'Nothing saved yet.'))
  }
  editor.history.on(show)
  editor.undoable.on(show)
  editor.movedOn.on(show)
  // "5 min ago" must not stay so for an hour; but a question waiting for its answer stays.
  setInterval(() => list.querySelector('.asking') ?? show(), 60_000)
  return h('div', { class: 'page' }, list)
}

const titleOf = (message: string) => message.split('\n')[0]
/** `AI (Claude Code)` → `Claude Code`. */
const nameOf = (author: string) => /^AI \((.+)\)$/.exec(author)?.[1] ?? author
const isAI = (author: string) => nameOf(author) !== author
