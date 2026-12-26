/** The frame around the picture: top bar, tool strip, status line, and where everything else goes. */

import type { Editor } from '../editor.ts'
import { exportDesign } from '../net.ts'
import { count, listed, plural } from '../text.ts'
import type { ToolName } from '../tools/tools.ts'
import { cutSlider } from './cut.ts'
import { button, h, icon, type IconName } from './dom.ts'
import { addSelectionHandles } from './handles.ts'
import type { BlockIcons } from './icons.ts'
import { toggleHelp } from './keys.ts'
import { middleNote, missingParts, notices, problemBanner, report } from './messages.ts'
import { sidePanel } from './panel.ts'
import { openCard } from './popover.ts'
import { copyBar, selectionBar } from './selection.ts'
import { suggestionBar } from './suggestion.ts'

const TOOLS: [ToolName, string, string][] = [
  ['look', 'Look', 'V'],
  ['select', 'Select', 'S'],
  ['place', 'Place', 'B'],
  ['erase', 'Erase', 'E'],
  ['paint', 'Paint', 'P'],
  ['pick', 'Pick a block', 'I'],
]

export function fillShell(editor: Editor, icons: BlockIcons, body: HTMLElement, view: HTMLElement, surface: HTMLElement): void {
  addSelectionHandles(editor, surface)
  const top = h('div', { class: 'dock top-dock' }, problemBanner(editor), suggestionBar(editor))
  editor.view.covered = () => (top.offsetHeight > 0 ? top.offsetTop + top.offsetHeight : 0)
  view.append(
    cutSlider(editor),
    middleNote(editor),
    top,
    h('div', { class: 'dock bottom' }, report(editor), notices(editor), selectionBar(editor, icons), copyBar(editor)),
  )
  body.append(topBar(editor, body), toolStrip(editor), view, sidePanel(editor, icons), statusLine(editor))
}

function topBar(editor: Editor, body: HTMLElement): HTMLElement {
  const name = h('h1', {})
  editor.name.on((value) => {
    name.textContent = name.title = value
    document.title = value ? `${value} · MonumentCraft` : 'MonumentCraft Schematic Studio'
  })
  const offline = h('span', { class: 'offline', role: 'status' }, 'Reconnecting…')
  const connection = () => (offline.hidden = editor.online.value || editor.trouble.value !== null)
  editor.online.on(connection)
  editor.trouble.on(connection)

  const { view } = editor
  const parallel = button({ label: 'Parallel view', key: 'O', icon: 'parallel', run: () => view.toggleParallel() })
  view.parallel.on((on) => parallel.setAttribute('aria-pressed', String(on)))
  const cut = button({ label: 'Cut open', key: 'X', icon: 'slice', run: () => view.toggleSlice() })
  view.slice.on((range) => cut.setAttribute('aria-pressed', String(range !== null)))
  const panel = button({
    label: 'Panel',
    icon: 'panel',
    class: 'panel-toggle',
    run: () => (editor.panel.value = !editor.panel.value),
  })
  editor.panel.on((open) => {
    panel.setAttribute('aria-expanded', String(open))
    body.toggleAttribute('data-panel', open)
  })
  panel.setAttribute('aria-controls', 'panel')
  const save = button({ label: 'Save point', key: 'Ctrl S', icon: 'save', text: true, run: () => askForNote(editor, save) })
  const exporting = button({
    label: 'Export',
    icon: 'export',
    text: true,
    run: async () => {
      exporting.disabled = true
      await download(editor)
      exporting.disabled = false
    },
  })
  return h(
    'header',
    { class: 'topbar' },
    h('a', { class: 'button square', href: '/', title: 'All designs', 'aria-label': 'All designs' }, icon('home')),
    name,
    offline,
    h('span', { class: 'gap' }),
    h(
      'div',
      { class: 'cluster' },
      button({ label: 'Undo', key: 'Ctrl Z', icon: 'undo', run: () => void editor.undo() }),
      button({ label: 'Redo', key: 'Ctrl Shift Z', icon: 'redo', run: () => void editor.redo() }),
    ),
    h(
      'div',
      { class: 'cluster' },
      button({ label: 'Show everything', key: 'Shift F', icon: 'frame', run: () => view.frame() }),
      parallel,
      cut,
    ),
    h('div', { class: 'cluster' }, save, exporting),
    h('div', { class: 'cluster' }, button({ label: 'Keys and mouse', key: '?', icon: 'help', run: toggleHelp }), panel),
  )
}

function askForNote(editor: Editor, by: HTMLElement): void {
  const note = h('input', { type: 'text', placeholder: 'What did you do? (optional)', 'aria-label': 'Note', maxlength: 200 })
  const card = openCard(
    by,
    'Save point',
    h(
      'form',
      {
        class: 'line',
        onsubmit: (event) => {
          event.preventDefault()
          card.hidePopover()
          void editor.save(note.value.trim())
        },
      },
      note,
      h('button', { type: 'submit', class: 'button primary' }, 'Save'),
    ),
  )
  note.focus()
}

async function download(editor: Editor): Promise<void> {
  editor.panel.value = false
  try {
    const { name, file } = await exportDesign(editor.slug)
    const address = URL.createObjectURL(file)
    h('a', { href: address, download: name }).click()
    setTimeout(() => URL.revokeObjectURL(address), 60_000)
    editor.say([`${name} is ready: ${count(Math.ceil(file.size / 1024))} KB.`, ...leftOut(editor)].join(' '))
  } catch (error) {
    editor.complain((error as Error).message)
  }
}

/** What James might think is in the file and isn't. */
function leftOut({ source, proposal }: Editor): string[] {
  const missing = missingParts(source.value!).map((name) => `“${name}”`)
  const out = []
  if (missing.length > 0) {
    out.push(`Not in it: the ${missing.length === 1 ? 'part' : 'parts'} ${listed(missing)}, which can’t be built.`)
  }
  if (proposal.value) out.push(`${proposal.value.who}’s suggestion isn’t in it: it still waits for your answer.`)
  return out
}

function toolStrip(editor: Editor): HTMLElement {
  const buttons = TOOLS.map(([name, label, key]) => {
    const tool = button({ label, key, icon: name as IconName, run: () => (editor.tool.value = name) })
    editor.tool.on((chosen) => tool.setAttribute('aria-pressed', String(chosen === name)))
    return tool
  })
  return h('div', { class: 'strip', role: 'toolbar', 'aria-label': 'Tools', 'aria-orientation': 'vertical' }, ...buttons)
}

function statusLine(editor: Editor): HTMLElement {
  const place = h('span', { class: 'place' })
  const state = h('span', { class: 'state' })
  const total = h('span', {})
  const working = h('span', { class: 'working' }, 'Working…')
  editor.hover.on((hit) => {
    place.textContent = hit ? hit.cell.join(' ') : ''
    state.textContent = hit && hit.id !== 0 ? editor.doc.name(hit.id).replace(/^minecraft:/, '') : ''
  })
  const { blocks, ready } = editor.view
  const count = () => (total.textContent = ready.value ? plural(blocks.value, 'block') : '')
  blocks.on(count)
  ready.on(count)
  let timer: ReturnType<typeof setTimeout> | undefined
  editor.busy.on((busy) => {
    clearTimeout(timer)
    working.hidden = true
    // Most answers come within a few milliseconds: only mention the slow ones.
    if (busy > 0) timer = setTimeout(() => (working.hidden = false), 300)
  })
  return h('footer', { class: 'status' }, place, state, h('span', { class: 'gap' }), working, total)
}
