/** The bar of a waiting suggestion: what it would do, three ways to look at it, and James's answer. */

import type { Editor } from '../editor.ts'
import type { ProposalInfo } from '../net.ts'
import type { ReviewView } from '../review.ts'
import { count, plural } from '../text.ts'
import { button, h } from './dom.ts'

const VIEWS: [ReviewView, string][] = [
  ['before', 'Before'],
  ['after', 'After'],
  ['difference', 'Difference'],
]
/** How long the bar mentions that the suggestion was brought up to date, in milliseconds. */
const MENTION_UPDATE = 5000

export function suggestionBar(editor: Editor): HTMLElement {
  const title = h('div', { class: 'title' })
  const steps = h('ol', { class: 'steps' })
  const remarks = h('div', { class: 'remarks' })
  const updated = h('span', { class: 'dim', role: 'status', hidden: true }, ' · updated just now')
  const views = VIEWS.map(([name, label]) => {
    const view = h('button', { type: 'button', class: 'button', onclick: () => editor.showReview(name) }, label)
    editor.view.review.on((shown) => view.setAttribute('aria-pressed', String(shown === name)))
    return view
  })
  const note = h('input', { type: 'text', placeholder: 'Why not? (optional)', 'aria-label': 'Why not', maxlength: 500 })
  const answer = async (send: () => Promise<void>) => {
    bar.inert = true
    await send()
    bar.inert = false
  }
  const refusal = h(
    'form',
    {
      class: 'line',
      hidden: true,
      onsubmit: (event) => {
        event.preventDefault()
        void answer(() => editor.reject(note.value.trim()))
      },
    },
    note,
    h('button', { type: 'submit', class: 'button filled' }, 'Reject'),
    button({ label: 'Back', icon: 'close', run: () => refuse(false) }),
  )
  const accept = h(
    'button',
    { type: 'button', class: 'button primary', onclick: () => void answer(() => editor.accept()) },
    'Accept',
  )
  const showWhere = button({ label: 'Show where', icon: 'frame', text: true, run: () => editor.showSuggestion() })
  editor.elsewhere.on((on) => showWhere.classList.toggle('calling', on))
  const main = h(
    'div',
    { class: 'actions' },
    h('div', { class: 'segments', role: 'group', 'aria-label': 'Show' }, ...views),
    showWhere,
    h('span', { class: 'gap' }),
    h('button', { type: 'button', class: 'button', onclick: () => refuse(true) }, 'Reject…'),
    accept,
  )
  const refuse = (on: boolean) => {
    refusal.hidden = !on
    main.hidden = on
    if (on) note.focus()
  }
  const bar = h(
    'div',
    { class: 'bar card suggestion', role: 'region', 'aria-label': 'Suggestion' },
    title,
    steps,
    remarks,
    main,
    refusal,
  )

  let shown: ProposalInfo | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  editor.proposal.on((proposal) => {
    bar.hidden = proposal === null
    if (!proposal) return
    if (proposal.id !== shown?.id) {
      note.value = ''
      refuse(false)
      updated.hidden = true
    } else if (proposal.revision !== shown.revision) {
      updated.hidden = false
      clearTimeout(timer)
      timer = setTimeout(() => (updated.hidden = true), MENTION_UPDATE)
    }
    shown = proposal
    accept.disabled = proposal.problem !== null
    showWhere.hidden = proposal.box === null
    const { who, label, labels } = proposal
    const what = labels.length > 1 ? `${labels.length} steps` : label
    title.replaceChildren(h('span', { class: 'label', title: what }, `${who} suggests: `, h('strong', {}, what), updated), counts(proposal))
    steps.hidden = labels.length < 2
    steps.replaceChildren(...labels.map((step) => h('li', { title: step }, step)))
    // The latest one is what James hasn't read yet.
    steps.scrollTop = steps.scrollHeight
    remarks.replaceChildren(...remarksOn(proposal))
  })
  return bar
}

function counts({ added, removed, changed }: ProposalInfo): HTMLElement {
  const parts: [string, string, number][] = [
    ['added', '+', added],
    ['removed', '−', removed],
    ['changed', '~', changed],
  ]
  const some = parts.filter(([, , n]) => n > 0)
  if (some.length === 0) return h('span', { class: 'counts' }, 'No blocks change')
  return h(
    'span',
    { class: 'counts' },
    ...some.map(([kind, sign, n]) => h('span', { class: kind, title: `${count(n)} ${kind}` }, `${sign}${count(n)}`)),
    'blocks',
  )
}

function remarksOn({ hand, stale, problem }: ProposalInfo): HTMLElement[] {
  const remarks: HTMLElement[] = []
  if (problem) remarks.push(h('p', { class: 'problem-text' }, `It can’t be built any more: ${problem}`))
  if (hand > 0) {
    const mark = h('span', { class: 'swatch striped', 'aria-hidden': 'true' })
    remarks.push(h('p', { class: 'warning-text' }, mark, `Replaces ${count(hand)} of your hand edits`))
  }
  if (stale > 0) {
    remarks.push(h('p', { class: 'dim' }, `The building changes under ${plural(stale, 'hand edit')}; the edits stay.`))
  }
  return remarks
}
