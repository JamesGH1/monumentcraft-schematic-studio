/** The blocks to build with: the one in hand, the recent ones, and all of them with a search. */

import type { Editor } from '../editor.ts'
import type { PlaceableBlock } from '../net.ts'
import { idOfState } from '../states.ts'
import { h, icon } from './dom.ts'
import type { BlockIcons } from './icons.ts'

export function blocksPage(editor: Editor, icons: BlockIcons): HTMLElement {
  const search = h('input', { type: 'search', placeholder: 'Search blocks', 'aria-label': 'Search blocks', spellcheck: false })
  const current = h('div', { class: 'current' })
  const recent = h('div', { class: 'grid', role: 'group', 'aria-label': 'Recent blocks' })
  const all = h('div', { class: 'scroll' })
  const none = h('p', { class: 'hint', hidden: true }, 'No block has that name.')
  const cells: { block: PlaceableBlock; words: string; cell: HTMLElement; section: HTMLElement }[] = []

  const cellFor = (id: string, name: string, state: string) =>
    h(
      'button',
      { type: 'button', class: 'block', title: name, 'aria-label': name, 'data-id': id, onclick: () => editor.choose(state) },
      icons.element(id),
    )
  const mark = () => {
    const id = idOfState(editor.block.value)
    for (const cell of [...recent.children, ...cells.map((c) => c.cell)]) {
      cell.toggleAttribute('data-chosen', cell.getAttribute('data-id') === id)
    }
  }
  const fill = (blocks: PlaceableBlock[]) => {
    cells.length = 0
    const groups = Map.groupBy(blocks, (block) => block.group)
    all.replaceChildren(
      none,
      ...[...groups].map(([group, list]) => {
        const grid = h('div', { class: 'grid' })
        const section = h('section', {}, h('h3', {}, group), grid)
        for (const block of list) {
          const cell = cellFor(block.id, block.name, block.state)
          cells.push({ block, words: `${block.name} ${block.id}`.toLowerCase(), cell, section })
          grid.append(cell)
        }
        return section
      }),
    )
    showCurrent()
  }
  const showCurrent = () => {
    const state = editor.block.value
    current.replaceChildren(
      icons.element(idOfState(state)),
      h('div', {}, h('strong', {}, editor.nameOf(state)), h('span', { class: 'dim' }, idOfState(state))),
    )
    recent.replaceChildren(
      ...editor.recent.value.map((other) => cellFor(idOfState(other), editor.nameOf(other), other)),
    )
    mark()
  }
  search.addEventListener('input', () => {
    const wanted = search.value.toLowerCase().split(/\s+/).filter(Boolean)
    const open = new Set<HTMLElement>()
    for (const { words, cell, section } of cells) {
      cell.hidden = !wanted.every((word) => words.includes(word))
      if (!cell.hidden) open.add(section)
    }
    for (const section of all.querySelectorAll('section')) section.hidden = !open.has(section)
    none.hidden = open.size > 0
    all.scrollTop = 0
  })
  search.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') cells.find(({ cell }) => !cell.hidden)?.cell.click()
    if (event.key === 'Enter' || event.key === 'Escape') search.blur()
  })
  editor.placeable.on(fill)
  editor.recent.on(showCurrent)
  return h(
    'div',
    { class: 'page' },
    current,
    recent,
    h('label', { class: 'search' }, icon('search'), search),
    all,
  )
}
