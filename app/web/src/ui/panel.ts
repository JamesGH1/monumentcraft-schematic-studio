/** The right side: its three pages and the tabs to them. */

import type { Editor } from '../editor.ts'
import { blocksPage } from './blocks.ts'
import { h } from './dom.ts'
import { historyPage } from './history.ts'
import type { BlockIcons } from './icons.ts'
import { partsPage } from './parts.ts'

export function sidePanel(editor: Editor, icons: BlockIcons): HTMLElement {
  const pages: Record<string, HTMLElement> = {
    Blocks: blocksPage(editor, icons),
    Parts: partsPage(editor),
    History: historyPage(editor),
  }
  const tabs = Object.keys(pages).map((name) =>
    h('button', { type: 'button', role: 'tab', id: `tab-${name}`, onclick: () => open(name) }, name),
  )
  // What wants to be looked at there shows on the tab.
  editor.source.on((source) => tabs[1].toggleAttribute('data-calls', (source?.stale.count ?? 0) > 0))
  const open = (name: string) => {
    for (const tab of tabs) {
      const chosen = tab.textContent === name
      tab.setAttribute('aria-selected', String(chosen))
      tab.tabIndex = chosen ? 0 : -1
    }
    for (const [key, page] of Object.entries(pages)) page.hidden = key !== name
  }
  const list = h('div', { role: 'tablist', class: 'tabs', 'aria-label': 'Panel' }, ...tabs)
  list.addEventListener('keydown', (event) => {
    const by = { ArrowRight: 1, ArrowLeft: -1 }[event.key]
    if (!by) return
    event.preventDefault()
    const next = tabs[(tabs.indexOf(document.activeElement as HTMLButtonElement) + by + tabs.length) % tabs.length]
    next.focus()
    open(next.textContent!)
  })
  for (const [name, page] of Object.entries(pages)) {
    page.setAttribute('role', 'tabpanel')
    page.setAttribute('aria-labelledby', `tab-${name}`)
  }
  open('Blocks')
  return h('aside', { class: 'panel', id: 'panel' }, list, ...Object.values(pages))
}
