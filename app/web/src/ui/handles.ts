/** Two knobs on the top and the bottom of the selection, to pull it up and down with the mouse. */

import type { Editor } from '../editor.ts'
import type { Box, Vec3 } from '../world.ts'
import { h } from './dom.ts'

/** Pixels between a face and its knob. */
const STAND_OFF = 18
/** Seen more steeply than this, a height can't be pointed at. */
const STEEPEST = 1.2

type Edge = 'top' | 'bottom'

/** On the surface itself, so that the wheel goes on zooming over them. */
export function addSelectionHandles(editor: Editor, surface: HTMLElement): void {
  const { rig } = editor.view.viewport
  let held: { edge: Edge; offset: number } | null = null

  const middleOf = (box: Box, edge: Edge): Vec3 => [
    (box[0] + box[3] + 1) / 2,
    edge === 'top' ? box[4] + 1 : box[1],
    (box[2] + box[5] + 1) / 2,
  ]
  /** The height on the upright line through the selection's middle that is nearest to the ray under the pointer. */
  const heightAt = (event: PointerEvent, box: Box): number => {
    const { origin, direction } = rig.ray(...editor.view.viewport.pointAt(event))
    const middle = middleOf(box, 'bottom')
    const arm = origin.map((n, i) => n - middle[i])
    const along = arm.reduce((sum, n, i) => sum + n * direction[i], 0)
    return middle[1] + (arm[1] - direction[1] * along) / (1 - direction[1] ** 2)
  }
  const lineOf = (box: Box, edge: Edge) => (edge === 'top' ? box[4] + 1 : box[1])

  const make = (edge: Edge) => {
    const knob = h('div', { class: 'pull', title: `Pull the ${edge} up or down (Shift Page ${edge === 'top' ? 'Up' : 'Down'})` })
    knob.addEventListener('pointerdown', (event) => {
      const box = editor.selection.value
      if (!box || event.button !== 0) return
      event.preventDefault()
      event.stopPropagation()
      knob.setPointerCapture(event.pointerId)
      held = { edge, offset: lineOf(box, edge) - heightAt(event, box) }
    })
    knob.addEventListener('pointermove', (event) => {
      event.stopPropagation()
      const box = editor.selection.value
      if (!held || !box) return
      const line = Math.round(heightAt(event, box) + held.offset)
      const next = [...box] as Box
      if (edge === 'top') next[4] = Math.max(line - 1, box[1])
      else next[1] = Math.min(line, box[4])
      if (String(next) !== String(box)) editor.selection.value = next
    })
    const letGo = () => (held = null)
    knob.addEventListener('pointerup', (event) => {
      event.stopPropagation()
      letGo()
    })
    knob.addEventListener('pointercancel', letGo)
    return { edge, knob }
  }
  const knobs = [make('top'), make('bottom')]

  const place = () => {
    const box = editor.selection.value
    const useful =
      box !== null && editor.tool.value === 'select' && !editor.tools.corner.value && !editor.tools.copying.active
    for (const { edge, knob } of knobs) {
      const at = useful && Math.abs(rig.pitch) < STEEPEST ? rig.project(middleOf(box, edge)) : null
      knob.hidden = at === null
      if (at) knob.style.transform = `translate(${at[0]}px, ${at[1] + (edge === 'top' ? -STAND_OFF : STAND_OFF)}px)`
    }
    return false
  }
  // With every frame, after the camera has moved: the knobs keep to the box.
  editor.view.viewport.steps.push(place)
  editor.tool.on(() => editor.view.viewport.invalidate())
  editor.tools.corner.on(() => editor.view.viewport.invalidate())
  surface.append(...knobs.map(({ knob }) => knob))
}
