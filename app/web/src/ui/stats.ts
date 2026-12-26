import type { Editor } from '../editor.ts'
import { count } from '../text.ts'
import { h } from './dom.ts'

declare global {
  interface Window {
    __studio?: Editor
  }
}

/** For `?stats`: frames per second, what a frame draws, and the editor itself for scripts and the console. */
export function showStats(editor: Editor, view: HTMLElement): void {
  const text = h('output', { class: 'stats' })
  view.append(text)
  window.__studio = editor
  const frames: number[] = []
  editor.view.viewport.onDrawn = (now) => {
    frames.push(now)
    while (frames[0] < now - 1000) frames.shift()
    const { calls, triangles } = editor.view.viewport.renderer.info.render
    text.textContent = `${frames.length} fps  ${count(calls)} draws  ${count(triangles)} triangles`
  }
}
