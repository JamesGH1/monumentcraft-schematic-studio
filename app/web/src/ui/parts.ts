/** The parts a design is made of, and bringing in a file as a new one. */

import type { Editor } from '../editor.ts'
import { importDesign, type Part } from '../net.ts'
import { count, plural } from '../text.ts'
import { asking } from './asking.ts'
import { button, h, icon } from './dom.ts'

export function partsPage(editor: Editor): HTMLElement {
  const list = h('div', { class: 'scroll' })
  editor.source.on((source) => {
    if (!source) return
    const { stale, parts } = source
    const content = [
      stale.count > 0 && staleNote(editor, stale.count),
      parts.length === 0 &&
        h('p', { class: 'hint' }, 'No parts yet. Ask your AI to generate something, bring in a file, or build by hand.'),
      // The list is read from the top of the build down.
      ...parts.toReversed().map((part) => partCard(editor, part)),
    ]
    list.replaceChildren(...content.filter((item) => item !== false))
  })
  const file = h('input', { type: 'file', accept: '.litematic', hidden: true })
  file.addEventListener('change', async () => {
    const [chosen] = file.files ?? []
    file.value = ''
    if (!chosen) return
    editor.say(`Bringing in ${chosen.name}…`)
    try {
      const { part, warnings } = await importDesign(editor.slug, chosen)
      editor.say(`${chosen.name} is now the part “${part}”.`)
      editor.showPart(part)
      if (warnings.length > 0) editor.report.value = { title: `Not everything in ${chosen.name} could be taken over`, lines: warnings }
    } catch (error) {
      editor.complain((error as Error).message)
    }
  })
  return h(
    'div',
    { class: 'page' },
    list,
    h(
      'div',
      { class: 'foot' },
      file,
      button({ label: 'Bring in a .litematic', icon: 'import', text: true, run: () => file.click() }),
    ),
  )
}

/** Edits by hand stay when what they were made on is rebuilt. That may be just right, or look odd now. */
function staleNote(editor: Editor, count: number): HTMLElement {
  const [stay, them] = count === 1 ? ['The edit stays as it was: does it', 'it'] : ['The edits stay as they were: do they', 'them']
  return h(
    'section',
    { class: 'note' },
    h('p', {}, `The building has changed under ${plural(count, 'hand edit')}. ${stay} still fit?`),
    h(
      'div',
      { class: 'ways' },
      h('button', { type: 'button', class: 'button small', onclick: () => void editor.showStale() }, `Show ${them}`),
      h('button', { type: 'button', class: 'button small', title: 'All is well: don’t mention this again', onclick: () => void editor.keepStale() }, `Keep ${them}`),
    ),
  )
}

function partCard(editor: Editor, part: Part): HTMLElement {
  const turned = [part.rotate && `turned ${part.rotate}°`, part.mirror && `mirrored in ${part.mirror}`].filter(Boolean)
  const facts: [string, string][] = [
    ['at', (part.at ?? [0, 0, 0]).join(' ')],
    ...(turned.length ? [['', turned.join(', ')] as [string, string]] : []),
    ...Object.entries(part.params ?? {}).map(([name, value]): [string, string] => [name, readable(value)]),
  ]
  return h(
    'section',
    { class: 'part' },
    h('h3', {}, icon(part.import ? 'import' : 'part'), part.id),
    h('p', { class: 'dim' }, part.import ? part.import.replace(/^imports\//, '') : (part.generator ?? '')),
    h('dl', {}, ...facts.map(([name, value]) => h('div', { class: 'row' }, h('dt', {}, name), h('dd', {}, value)))),
    h(
      'div',
      { class: 'ways' },
      part.box && h('button', { type: 'button', class: 'button small', onclick: () => editor.showPart(part.id) }, 'Show'),
      asking({ label: 'Remove', question: `Remove “${part.id}” from the design? You can undo it.`, yes: 'Remove', run: () => editor.removePart(part.id) }),
    ),
  )
}

const readable = (value: unknown): string =>
  typeof value === 'number' ? count(value) : typeof value === 'string' ? value : JSON.stringify(value)
