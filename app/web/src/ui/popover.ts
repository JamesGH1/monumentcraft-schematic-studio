import { h } from './dom.ts'

/** A small card beside the thing that opened it. Esc or a click elsewhere closes it, and it is gone. */
export function openCard(beside: HTMLElement, title: string, ...content: (Node | string)[]): HTMLElement {
  const card = h('div', { popover: 'auto', class: 'card floating' }, h('h3', {}, title), ...content)
  card.addEventListener('toggle', (event) => {
    if ((event as ToggleEvent).newState === 'closed') card.remove()
  })
  document.body.append(card)
  card.showPopover()
  const at = beside.getBoundingClientRect()
  const { width, height } = card.getBoundingClientRect()
  const left = Math.min(Math.max(at.left + (at.width - width) / 2, 8), innerWidth - width - 8)
  const above = at.top - height - 8
  card.style.left = `${left}px`
  card.style.top = `${above >= 8 ? above : Math.min(at.bottom + 8, innerHeight - height - 8)}px`
  return card
}
