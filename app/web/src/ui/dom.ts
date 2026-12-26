/** Building the page's elements. */

type Child = Node | string | null | undefined | false
type Attributes = Record<string, string | number | boolean | EventListener | undefined>

/** `h('button', { class: 'tool', onclick: … }, 'Text')`. A true attribute is set empty, a false one left out. */
export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attributes: Attributes = {},
  ...children: Child[]
): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag)
  for (const [name, value] of Object.entries(attributes)) {
    if (typeof value === 'function') element.addEventListener(name.slice(2), value)
    else if (value !== undefined && value !== false) element.setAttribute(name, value === true ? '' : String(value))
  }
  element.append(...children.filter((child): child is Node | string => child != null && child !== false))
  return element
}

// Drawn on a 20x20 grid with 1.5 pixel lines.
const ICONS = {
  look: 'M2.5 10S5.3 4.8 10 4.8 17.5 10 17.5 10 14.7 15.2 10 15.2 2.5 10 2.5 10z M10 7.8a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 0 0 0-4.4z',
  select: 'M3.5 7V3.5H7 M13 3.5h3.5V7 M16.5 13v3.5H13 M7 16.5H3.5V13 M10 7.5v5 M7.5 10h5',
  place: 'M10 2.8l6.3 3.6v7.2L10 17.2l-6.3-3.6V6.4z M3.7 6.4L10 10l6.3-3.6 M10 10v7.2',
  erase: 'M8.2 16.5L3.4 11.7a1.4 1.4 0 0 1 0-2l5.8-5.8a1.4 1.4 0 0 1 2 0l5.2 5.2a1.4 1.4 0 0 1 0 2L11 16.5z M6.6 6.5l7.2 7.2 M8.2 16.5h8.3',
  paint: 'M3.5 4h10.5v4.5H3.5z M14 6.2h2.5v4.3H9.7V13 M8.4 13H11v4H8.4z',
  pick: 'M11.4 5.4l3.2 3.2 M9.8 7l3.2 3.2-6.6 6.6-3.4.2.2-3.4z M12.6 4.2l1-1a1.7 1.7 0 0 1 2.4 0l.8.8a1.7 1.7 0 0 1 0 2.4l-1 1z',
  undo: 'M7.2 4L3.8 7.4l3.4 3.4 M3.8 7.4h7.7a4.6 4.6 0 0 1 0 9.2H7.5',
  redo: 'M12.8 4l3.4 3.4-3.4 3.4 M16.2 7.4H8.5a4.6 4.6 0 0 0 0 9.2h4',
  save: 'M10 6.8a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4z M10 2.5v4.3 M10 13.2v4.3',
  export: 'M10 12.5V3 M6.3 6.5L10 2.8l3.7 3.7 M3.5 12.5v4h13v-4',
  import: 'M10 3v9.5 M6.3 9L10 12.7 13.7 9 M3.5 12.5v4h13v-4',
  frame: 'M3 7V3h4 M13 3h4v4 M17 13v4h-4 M7 17H3v-4 M7 7.5h6v5H7z',
  slice: 'M2.5 10h15 M5 6.5V3.8h10v2.7 M5 13.5v2.7h10v-2.7',
  parallel: 'M3.5 6.5h9v10h-9z M3.5 6.5l4-3h9v10l-4 3 M12.5 6.5l4-3',
  perspective: 'M2.8 4.5l8 2v7l-8 2z M10.8 6.5l6.4 1v5l-6.4 1',
  help: 'M7.4 7.4a2.7 2.7 0 1 1 3.9 2.4c-.9.5-1.3 1-1.3 2 M10 14.8v.2 M10 2.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15z',
  panel: 'M3 4h14v12H3z M12 4v12',
  close: 'M5 5l10 10 M15 5L5 15',
  home: 'M3.5 9L10 3.5 16.5 9 M5.3 7.8v8.7h9.4V7.8',
  search: 'M8.8 3.5a5.3 5.3 0 1 0 0 10.6 5.3 5.3 0 0 0 0-10.6z M12.7 12.7l4 4',
  copy: 'M7 7h9.5v9.5H7z M13 7V3.5H3.5V13H7',
  trash: 'M4 5.5h12 M8 5.5V3.3h4v2.2 M5.3 5.5l.8 11.2h7.8l.8-11.2 M8.4 8.5v5.2 M11.6 8.5v5.2',
  rotate: 'M15.8 7.2A6.5 6.5 0 1 0 16.5 10 M16.4 3.2v4.2h-4.2',
  mirror: 'M10 3v14 M7.5 6L3 14.5h4.5z M12.5 6l4.5 8.5h-4.5z',
  check: 'M4 10.5l4 4 8-9',
  part: 'M10 3l7 3.7-7 3.7-7-3.7z M3 10.2l7 3.7 7-3.7 M3 13.6l7 3.7 7-3.7',
  reveal: 'M10 3l7 3.7-7 3.7-7-3.7z M3 12.5l7 3.7 7-3.7',
} as const

export type IconName = keyof typeof ICONS

export function icon(name: IconName): SVGSVGElement {
  const space = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(space, 'svg')
  svg.setAttribute('viewBox', '0 0 20 20')
  svg.setAttribute('aria-hidden', 'true')
  svg.classList.add('icon')
  const path = document.createElementNS(space, 'path')
  path.setAttribute('d', ICONS[name])
  svg.append(path)
  return svg
}

interface ButtonOptions {
  label: string
  /** Shown in the tooltip after the label. */
  key?: string
  icon?: IconName
  /** Show the label itself, not only the icon. */
  text?: boolean
  class?: string
  run: () => void
}

export function button({ label, key, icon: name, text, class: extra, run }: ButtonOptions): HTMLButtonElement {
  return h(
    'button',
    {
      type: 'button',
      class: ['button', !text && 'square', extra].filter(Boolean).join(' '),
      title: key ? `${label} (${key})` : label,
      'aria-label': label,
      onclick: run,
    },
    name && icon(name),
    text && h('span', {}, label),
  )
}
