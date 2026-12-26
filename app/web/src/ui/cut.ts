/** Two handles on a tall track: what lies above the one or below the other is cut away. */

import type { Editor } from '../editor.ts'
import { h } from './dom.ts'

export function cutSlider({ view }: Editor): HTMLElement {
  const span = h('div', { class: 'cut-span' })
  const handles = (['top', 'bottom'] as const).map((edge) => {
    const label = h('span', {})
    const handle = h(
      'div',
      {
        class: `cut-handle ${edge}`,
        role: 'slider',
        tabindex: 0,
        'aria-orientation': 'vertical',
        'aria-label': edge === 'top' ? 'Top of what is shown' : 'Bottom of what is shown',
      },
      label,
    )
    handle.addEventListener('pointerdown', (event) => {
      event.preventDefault()
      event.stopPropagation()
      handle.focus()
      handle.setPointerCapture(event.pointerId)
    })
    handle.addEventListener('pointermove', (event) => {
      if (!handle.hasPointerCapture(event.pointerId)) return
      const box = view.bounds.value
      const range = view.slice.value
      if (!box || !range) return
      const frame = track.getBoundingClientRect()
      const share = 1 - (event.clientY - frame.top) / frame.height
      const line = box[1] + share * (box[4] - box[1] + 1)
      const wanted = edge === 'top' ? Math.round(line) - 1 : Math.round(line)
      if (wanted !== range[edge]) view.moveSlice(edge, wanted - range[edge])
    })
    handle.addEventListener('keydown', (event) => {
      const by = { ArrowUp: 1, ArrowDown: -1, PageUp: 8, PageDown: -8 }[event.key]
      if (!by) return
      event.preventDefault()
      event.stopPropagation()
      view.moveSlice(edge, by)
    })
    return { edge, handle, label }
  })
  const track = h('div', { class: 'cut-track' }, span, ...handles.map(({ handle }) => handle))
  const slider = h('div', { class: 'cut' }, track)
  const show = () => {
    const [range, box] = [view.slice.value, view.bounds.value]
    slider.hidden = !range || !box
    if (!range || !box) return
    const height = box[4] - box[1] + 1
    const share = (line: number) => Math.min(Math.max((line - box[1]) / height, 0), 1) * 100
    const [low, high] = [share(range.bottom), share(range.top + 1)]
    span.style.bottom = `${low}%`
    span.style.top = `${100 - high}%`
    for (const { edge, handle, label } of handles) {
      handle.style.bottom = `${edge === 'top' ? high : low}%`
      label.textContent = String(range[edge])
      handle.setAttribute('aria-valuemin', String(box[1]))
      handle.setAttribute('aria-valuemax', String(box[4]))
      handle.setAttribute('aria-valuenow', String(range[edge]))
    }
  }
  view.slice.on(show)
  view.bounds.on(show)
  return slider
}
