import './ui/style.css'
import { Editor } from './editor.ts'
import { getPlaceable } from './net.ts'
import { h } from './ui/dom.ts'
import { showHome } from './ui/home.ts'
import { BlockIcons } from './ui/icons.ts'
import { listenToKeys } from './ui/keys.ts'
import { fillShell } from './ui/shell.ts'

const slug = /^\/d\/([^/]+)$/.exec(location.pathname)?.[1]
const options = new URLSearchParams(location.search)

if (slug === undefined) void showHome(document.body)
else openEditor(decodeURIComponent(slug))

function openEditor(design: string): void {
  const canvas = h('canvas', { 'aria-label': 'The build in 3D' })
  const surface = h('div', { class: 'surface', tabindex: 0 }, canvas)
  const view = h('main', { class: 'view' }, surface)
  document.body.classList.add('editor')
  const icons = new BlockIcons()
  let editor: Editor
  try {
    editor = new Editor(design, canvas, surface)
  } catch (error) {
    // Nearly always a browser without 3D.
    view.append(h('div', { class: 'middle card' }, h('strong', {}, 'This browser can’t show 3D'), h('span', {}, (error as Error).message)))
    document.body.append(view)
    return
  }
  fillShell(editor, icons, document.body, view, surface)
  listenToKeys(editor, surface)
  let asked = false
  editor.view.ready.on(async (ready) => {
    if (!ready || asked) return
    asked = true
    const openedMs = Math.round(performance.now())
    const blocks = await getPlaceable().catch((error: Error) => editor.complain(error.message))
    if (!blocks) return
    editor.placeable.value = blocks
    await icons.draw(editor)
    // Again, now with pictures.
    editor.placeable.value = [...blocks]
    if (options.has('bench')) await (await import('./bench.ts')).runBench(editor, openedMs)
  })
  if (options.has('stats')) void import('./ui/stats.ts').then(({ showStats }) => showStats(editor, view))
}
