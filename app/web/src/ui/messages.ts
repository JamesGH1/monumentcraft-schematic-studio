/** What the studio tells James over the picture: in passing, until he closes it, or for as long as it is true. */

import type { Editor } from '../editor.ts'
import type { Source } from '../net.ts'
import { plural } from '../text.ts'
import { button, h } from './dom.ts'

const SECONDS = { info: 4, action: 12, problem: 9 }
/** More text, more time. */
const SECONDS_PER_LETTER = 0.03

/** One line that goes away by itself, but not while the pointer is on it. */
export function notices(editor: Editor): HTMLElement {
  const text = h('span', {})
  const act = h('button', { type: 'button', class: 'button filled' })
  const card = h(
    'div',
    { class: 'notice card' },
    text,
    act,
    button({ label: 'Close', icon: 'close', run: () => (editor.notice.value = null) }),
  )
  let timer: ReturnType<typeof setTimeout> | undefined
  const wait = () => {
    clearTimeout(timer)
    const { notice } = editor
    if (!notice.value) return
    const { action, kind, text } = notice.value
    const seconds = SECONDS[action ? 'action' : kind] + text.length * SECONDS_PER_LETTER
    timer = setTimeout(() => (notice.value = null), seconds * 1000)
  }
  editor.notice.on((notice) => {
    card.hidden = notice === null
    wait()
    if (!notice) return
    text.textContent = notice.text
    card.classList.toggle('problem', notice.kind === 'problem')
    act.hidden = !notice.action
    act.textContent = notice.action?.label ?? ''
  })
  act.addEventListener('click', () => {
    const { value } = editor.notice
    editor.notice.value = null
    value?.action?.run()
  })
  card.addEventListener('pointerenter', () => clearTimeout(timer))
  card.addEventListener('pointerleave', wait)
  return h('div', { 'aria-live': 'polite' }, card)
}

/** A list that stays until it is closed, such as what an import had to leave out. */
export function report(editor: Editor): HTMLElement {
  const title = h('strong', {})
  const lines = h('ul', {})
  const card = h(
    'section',
    { class: 'report card', role: 'region', 'aria-label': 'Report' },
    h('header', {}, title, button({ label: 'Close', icon: 'close', run: () => (editor.report.value = null) })),
    lines,
  )
  editor.report.on((value) => {
    card.hidden = value === null
    if (!value) return
    title.textContent = value.title
    lines.replaceChildren(...value.lines.map((line) => h('li', {}, line)))
  })
  return card
}

/** The parts that can't be built, by name. */
export const missingParts = ({ problems }: Source): string[] => [
  ...new Set(problems.flatMap((problem) => /part '([^']+)'/.exec(problem)?.[1] ?? [])),
]

/** Parts that can't be built are missing from the picture: that must not look as if they were deleted. */
export function problemBanner(editor: Editor): HTMLElement {
  const text = h('p', {})
  const list = h('ul', {})
  const banner = h(
    'section',
    { class: 'banner card', role: 'alert' },
    text,
    h('details', {}, h('summary', {}, 'What went wrong'), list),
  )
  editor.source.on((source) => {
    const problems = source?.problems ?? []
    banner.hidden = problems.length === 0
    if (problems.length === 0) return
    const names = missingParts(source!)
    const what =
      names.length === 1
        ? `The part “${names[0]}” can’t be built, so it is missing from the picture. It is not deleted.`
        : `${plural(Math.max(names.length, 1), 'part')} can’t be built and are missing from the picture. They are not deleted.`
    text.replaceChildren(
      h('strong', {}, what),
      ' Edits wait until this is repaired: ask the AI that made it, or go back to an earlier version under History.',
    )
    list.replaceChildren(...problems.map((problem) => h('li', {}, problem)))
  })
  return banner
}

/** In the middle: that a slow opening goes on, that a design is empty, or why there is nothing to see. */
export function middleNote(editor: Editor): HTMLElement {
  const title = h('strong', {})
  const more = h('span', {})
  const ways = h(
    'div',
    { class: 'line' },
    h('a', { class: 'button filled', href: '/' }, 'All designs'),
    h('button', { type: 'button', class: 'button', onclick: () => location.reload() }, 'Try again'),
  )
  const note = h('div', { class: 'middle', role: 'status', hidden: true }, title, more, ways)
  let slow = false
  setTimeout(() => {
    slow = true
    show()
  }, 1500)
  const say = (heading: string, text: string, stuck = false) => {
    title.textContent = heading
    more.textContent = text
    ways.hidden = !stuck
    note.classList.toggle('card', stuck)
    note.hidden = false
  }
  const show = () => {
    const { trouble, view } = editor
    if (trouble.value) return say('This can’t be shown', trouble.value, true)
    if (!view.ready.value) {
      note.hidden = true
      if (slow) say('Opening…', 'The very first time, Minecraft’s block models are prepared. That takes about ten seconds, once.')
    } else if (view.bounds.value || editor.source.value?.problems.length) note.hidden = true
    else say('Nothing here yet', 'Ask your AI to build something, bring in a .litematic under Parts, or press B and place a block.')
  }
  editor.view.ready.on(show)
  editor.view.bounds.on(show)
  editor.trouble.on(show)
  editor.source.on(show)
  return note
}
