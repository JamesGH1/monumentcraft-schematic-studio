/** The first page: the designs there are, and a new one. */

import { createDesign, listDesigns } from '../net.ts'
import { ago } from '../text.ts'
import { h } from './dom.ts'

export async function showHome(body: HTMLElement): Promise<void> {
  const problem = h('p', { class: 'note problem', role: 'alert', hidden: true })
  const complain = (error: unknown) => {
    problem.textContent = (error as Error).message
    problem.hidden = false
  }
  const name = h('input', { type: 'text', placeholder: 'Name of a new design', 'aria-label': 'Name of a new design', maxlength: 80, required: true })
  const create = async (event: Event) => {
    event.preventDefault()
    try {
      location.href = `/d/${(await createDesign(name.value.trim())).slug}`
    } catch (error) {
      complain(error)
    }
  }
  const list = h('ul', { class: 'designs' })
  body.classList.add('home')
  body.append(
    h(
      'main',
      {},
      h('h1', {}, 'MonumentCraft Schematic Studio'),
      problem,
      list,
      h('form', { class: 'line', onsubmit: (event) => void create(event) }, name, h('button', { type: 'submit', class: 'button primary' }, 'New design')),
    ),
  )
  try {
    const designs = await listDesigns()
    list.replaceChildren(
      ...designs.map((design) =>
        h(
          'li',
          {},
          h('a', { href: `/d/${design.slug}` }, h('strong', {}, design.name), h('span', { class: 'dim' }, ago(design.changed))),
        ),
      ),
    )
    if (designs.length === 0) list.replaceWith(h('p', { class: 'hint' }, 'No designs yet. Give the first one a name.'))
  } catch (error) {
    complain(error)
  }
}
