/** A button for something large: one click asks, right there, and the second does it. */

import { h } from './dom.ts'

interface Asking {
  label: string
  question: string
  /** The word on the button that does it. */
  yes: string
  run: () => Promise<void>
}

export function asking({ label, question, yes, run }: Asking): HTMLElement {
  const place = h('div', { class: 'ask' })
  // Who pressed the last button with the keyboard goes on from the new one.
  const goOnFrom = (next: HTMLElement, event: Event) => {
    if ((event as MouseEvent).detail === 0) next.focus()
  }
  const ask = (event: Event) => {
    const go = h('button', { type: 'button', class: 'button small primary' }, yes)
    go.addEventListener('click', async () => {
      place.inert = true
      await run()
      place.inert = false
      rest()
    })
    const cancel = (event: Event) => goOnFrom(rest(), event)
    place.classList.add('asking')
    place.replaceChildren(h('span', {}, question), go, h('button', { type: 'button', class: 'button small', onclick: cancel }, 'Cancel'))
    goOnFrom(go, event)
  }
  const rest = (): HTMLElement => {
    const first = h('button', { type: 'button', class: 'button small', onclick: ask }, label)
    place.classList.remove('asking')
    place.replaceChildren(first)
    return first
  }
  rest()
  return place
}
