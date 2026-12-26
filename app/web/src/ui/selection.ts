/** The bar under a selection or a copy: what it holds, and what can be done with it. */

import type { Editor } from '../editor.ts'
import { idOfState } from '../states.ts'
import { countIn, sizeOf, volumeOf, type Where } from '../tools/edits.ts'
import { count, plural } from '../text.ts'
import { button, h } from './dom.ts'
import type { BlockIcons } from './icons.ts'
import { openCard } from './popover.ts'

const WHERE: [Where, string][] = [
  ['all', 'Everything'],
  ['air', 'Only empty space'],
  ['solid', 'Only blocks'],
  ['walls', 'Four walls'],
  ['shell', 'Walls, floor and top'],
]

/** Counting millions of cells takes a moment: wait until the box stands still. */
const COUNT_DELAY = 120

export function deleteSelection(editor: Editor): void {
  const box = editor.selection.value
  if (box) void editor.fill(box, 'minecraft:air', 'solid', 'Delete')
}

export function selectionBar(editor: Editor, icons: BlockIcons): HTMLElement {
  const summary = h('div', { class: 'summary', role: 'status' })
  const bar = h(
    'div',
    { class: 'bar card', role: 'toolbar', 'aria-label': 'Selection' },
    summary,
    h(
      'div',
      { class: 'actions' },
      button({ label: 'Fill', icon: 'place', text: true, run: () => openFill(editor, icons, bar) }),
      button({ label: 'Replace', icon: 'paint', text: true, run: () => openReplace(editor, icons, bar) }),
      button({ label: 'Copy', key: 'Ctrl C', icon: 'copy', text: true, run: () => editor.tools.copying.start() }),
      button({ label: 'Delete', key: 'Delete', icon: 'trash', text: true, run: () => deleteSelection(editor) }),
      button({ label: 'Show the part again (removes hand edits here)', icon: 'reveal', run: () => showPart(editor) }),
    ),
  )
  let timer: ReturnType<typeof setTimeout> | undefined
  const recount = () => {
    const box = editor.selection.value
    if (!box) return
    const size = sizeOf(box).map(count).join(' × ')
    const single = volumeOf(box) === 1
    if (!single && summary.textContent === '') summary.textContent = size
    clearTimeout(timer)
    timer = setTimeout(
      () => {
        if (single) {
          const name = editor.view.nameAt([box[0], box[1], box[2]])
          summary.replaceChildren(h('strong', {}, editor.nameOf(name)))
          return
        }
        const total = [...countIn(box, editor.view.sections).values()].reduce((a, b) => a + b, 0)
        summary.replaceChildren(h('strong', {}, size), h('span', { class: 'dim' }, plural(total, 'block')))
      },
      single ? 0 : COUNT_DELAY,
    )
  }
  const show = () => {
    bar.hidden = editor.tools.copying.active || editor.selection.value === null
    recount()
  }
  editor.selection.on(show)
  editor.view.blocks.on(recount)
  editor.view.review.on(recount)
  editor.tools.copying.copy.on(show)
  return bar
}

export function copyBar(editor: Editor): HTMLElement {
  const bar = h(
    'div',
    { class: 'bar card', role: 'toolbar', 'aria-label': 'Copy' },
    h('div', { class: 'summary' }, 'Click where the copy goes'),
    h(
      'div',
      { class: 'actions' },
      button({ label: 'Turn', key: 'R', icon: 'rotate', text: true, run: () => editor.tools.copying.rotate() }),
      button({ label: 'Mirror', key: 'M', icon: 'mirror', text: true, run: () => editor.tools.copying.mirror() }),
      button({ label: 'Set down', key: 'Enter', icon: 'check', text: true, run: () => void editor.tools.copying.setDown(false) }),
      button({ label: 'Cancel', key: 'Esc', icon: 'close', run: () => editor.tools.copying.stop() }),
    ),
  )
  editor.tools.copying.copy.on((copy) => (bar.hidden = copy === null))
  return bar
}

function showPart(editor: Editor): void {
  const box = editor.selection.value
  if (box) void editor.clearEdits(box)
}

const blockRow = (editor: Editor, icons: BlockIcons, state: string) =>
  h('div', { class: 'block-row' }, icons.element(idOfState(state)), h('span', {}, editor.nameOf(state)))

function openFill(editor: Editor, icons: BlockIcons, by: HTMLElement): void {
  const box = editor.selection.value
  if (!box) return
  editor.beginEdit()
  const block = editor.block.value
  const card = openCard(
    by,
    'Fill the selection',
    h('p', { class: 'field' }, 'With', blockRow(editor, icons, block)),
    h('p', { class: 'hint' }, 'Choose another block in the Blocks panel.'),
    h(
      'div',
      { class: 'choices' },
      ...WHERE.map(([where, label]) =>
        button({
          label,
          text: true,
          run: () => {
            card.hidePopover()
            void editor.fill(box, block, where, `Fill with ${editor.nameOf(block)}`)
          },
        }),
      ),
    ),
  )
}

function openReplace(editor: Editor, icons: BlockIcons, by: HTMLElement): void {
  const box = editor.selection.value
  if (!box) return
  editor.beginEdit()
  const block = editor.block.value
  const totals = new Map<string, number>()
  for (const [id, n] of countIn(box, editor.view.sections)) {
    const name = idOfState(editor.doc.name(id))
    totals.set(name, (totals.get(name) ?? 0) + n)
  }
  const found = [...totals].sort((a, b) => b[1] - a[1])
  const card = openCard(
    by,
    'Replace in the selection',
    h('p', { class: 'field' }, 'Becomes', blockRow(editor, icons, block)),
    h('p', { class: 'hint' }, found.length ? 'Click the block to replace:' : 'There are no blocks in the selection.'),
    h(
      'div',
      { class: 'choices list' },
      ...found.map(([id, n]) => {
        const label = `Replace ${editor.nameOf(id)}`
        return h(
          'button',
          {
            type: 'button',
            class: 'button wide',
            'aria-label': label,
            onclick: () => {
              card.hidePopover()
              void editor.replace(box, id, idOfState(block), `${label} by ${editor.nameOf(block)}`)
            },
          },
          blockRow(editor, icons, id),
          h('span', { class: 'dim' }, count(n)),
        )
      }),
    ),
  )
}
