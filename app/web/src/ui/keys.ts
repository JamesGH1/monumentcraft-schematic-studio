/** Every keyboard shortcut, once: the page obeys this table and the help sheet prints it. */

import type { Editor } from '../editor.ts'
import type { ToolName } from '../tools/tools.ts'
import type { ViewName } from '../view.ts'
import { h } from './dom.ts'
import { deleteSelection } from './selection.ts'

interface Shortcut {
  keys: string[]
  /** How the help sheet writes the keys, when not simply as they are. */
  shown?: string
  does: string
  /** Goes on while the keys are held. Others act once: holding X must not flicker. */
  repeats?: boolean
  run: (editor: Editor, event: KeyboardEvent) => void
}

const tool = (key: string, does: string, name: ToolName): Shortcut => ({
  keys: [key],
  does,
  run: (editor) => (editor.tool.value = name),
})
const SIDES: ViewName[] = ['front', 'back', 'left', 'right', 'top', 'bottom']
const move = (keys: string[], shown: string, does: string, run: Shortcut['run']): Shortcut => ({ keys, shown, does, run, repeats: true })

const DIRECTIONS: Record<string, [right: number, away: number, up: number]> = {
  arrowright: [1, 0, 0],
  arrowleft: [-1, 0, 0],
  arrowup: [0, 1, 0],
  arrowdown: [0, -1, 0],
  pageup: [0, 0, 1],
  pagedown: [0, 0, -1],
}
const ARROWS = Object.keys(DIRECTIONS)

export const SHORTCUTS: Record<string, Shortcut[]> = {
  Tools: [
    tool('v', 'Look around, inspect a block', 'look'),
    tool('s', 'Select a box', 'select'),
    tool('b', 'Place blocks', 'place'),
    tool('e', 'Erase blocks', 'erase'),
    tool('p', 'Paint over blocks', 'paint'),
    tool('i', 'Pick a block from the build', 'pick'),
  ],
  View: [
    {
      keys: SIDES.map((_, i) => String(i + 1)),
      shown: '1 to 6',
      does: `From the ${SIDES.join(', ')}`,
      run: (editor, event) => editor.lookFrom(SIDES[Number(event.key) - 1]),
    },
    { keys: ['f'], does: 'Show the selection, or everything', run: (editor) => editor.frameSelection() },
    { keys: ['shift+f'], shown: 'Shift F', does: 'Show everything', run: (editor) => editor.view.frame() },
    { keys: ['o'], does: 'Perspective or parallel', run: (editor) => editor.view.toggleParallel() },
    { keys: ['+', '='], shown: '+', does: 'Closer', repeats: true, run: (editor) => editor.controls.zoomStep(-0.3) },
    { keys: ['-'], does: 'Further away', repeats: true, run: (editor) => editor.controls.zoomStep(0.3) },
  ],
  Cut: [
    { keys: ['x'], does: 'Cut the build open', run: (editor) => editor.view.toggleSlice() },
    move([',', '.', '[', ']'], ', and .', 'Lower or raise the cut', (editor, e) =>
      editor.view.moveSlice('top', '.]'.includes(e.key) ? 1 : -1),
    ),
    move(['<', '>', '{', '}'], 'Shift with those', 'The same for its bottom', (editor, e) =>
      editor.view.moveSlice('bottom', '>}'.includes(e.key) ? 1 : -1),
    ),
  ],
  'Selection and copies': [
    move(ARROWS, 'Arrows, Page Up, Page Down', 'Move it', (editor, e) =>
      editor.tools.nudge(...DIRECTIONS[e.key.toLowerCase()]),
    ),
    move(
      ARROWS.map((key) => `shift+${key}`),
      'Shift with those',
      'Pull a side of the selection out',
      (editor, e) => editor.tools.stretch(...DIRECTIONS[e.key.toLowerCase()], false),
    ),
    move(
      ARROWS.map((key) => `alt+shift+${key}`),
      'Alt Shift with those',
      'Push a side of the selection in',
      (editor, e) => editor.tools.stretch(...DIRECTIONS[e.key.toLowerCase()], true),
    ),
    { keys: ['ctrl+c'], shown: 'Ctrl C', does: 'Copy the selection', run: (editor) => editor.tools.copying.start() },
    { keys: ['r'], does: 'Turn the copy', run: (editor) => editor.tools.copying.rotate() },
    { keys: ['m'], does: 'Mirror the copy', run: (editor) => editor.tools.copying.mirror() },
    { keys: ['enter'], shown: 'Enter', does: 'Set the copy down', run: (editor) => void editor.tools.copying.setDown(false) },
    { keys: ['delete', 'backspace'], shown: 'Delete', does: 'Delete the selection', run: deleteSelection },
    { keys: ['escape'], shown: 'Esc', does: 'Let go', run: (editor) => editor.tools.escape() },
  ],
  Design: [
    { keys: ['ctrl+z'], shown: 'Ctrl Z', does: 'Take back what you last did or accepted', repeats: true, run: (editor) => void editor.undo() },
    { keys: ['ctrl+shift+z', 'ctrl+y'], shown: 'Ctrl Shift Z', does: 'Bring it back', repeats: true, run: (editor) => void editor.redo() },
    { keys: ['ctrl+s'], shown: 'Ctrl S', does: 'Make a save point', run: (editor) => void editor.save('') },
    { keys: [' '], shown: 'Hold Space', does: 'Compare with and without the suggestion', run: holdToCompare },
    { keys: ['?'], does: 'This list', run: () => toggleHelp() },
  ],
}

/** For as long as the key is down, the other side of the comparison. */
function holdToCompare({ view, proposal }: Editor): void {
  if (!proposal.value) return
  const shown = view.review.value
  view.showReview(shown === 'before' ? 'after' : 'before')
  const letGo = () => {
    view.showReview(shown)
    removeEventListener('keyup', letGo)
    removeEventListener('blur', letGo)
  }
  addEventListener('keyup', letGo)
  addEventListener('blur', letGo)
}

const byKey = new Map(
  Object.values(SHORTCUTS).flatMap((group) => group.flatMap((shortcut) => shortcut.keys.map((key) => [key, shortcut]))),
)

export function listenToKeys(editor: Editor, surface: HTMLElement): void {
  // A mouse click leaves the keys with the button; the next Space or arrow is meant for the picture. Clicks
  // made with the keyboard count no presses, and stay where they are.
  addEventListener('click', (event) => {
    const clicked = (event.target as Element).closest?.('button, a, summary')
    if (event.detail > 0 && clicked && clicked.contains(document.activeElement)) surface.focus({ preventScroll: true })
  })
  addEventListener('keydown', (event) => {
    const target = event.target as HTMLElement
    if (target.closest('input, textarea, select') || document.querySelector(':popover-open')) return
    // Buttons keep their own keys.
    if (target.closest('button, a') && (event.key === ' ' || event.key === 'Enter')) return
    const shortcut = byKey.get(nameOf(event))
    if (!shortcut) return
    event.preventDefault()
    if (event.repeat && !shortcut.repeats) return
    // Held undo goes one step at a time, as fast as the answers come.
    if (event.repeat && shortcut.keys[0].startsWith('ctrl') && editor.busy.value > 0) return
    shortcut.run(editor, event)
  })
}

/** `alt+ctrl+shift+key`; Shift only counts for keys that aren't another sign with it. */
function nameOf(event: KeyboardEvent): string {
  const key = event.key.toLowerCase()
  const named = key.length > 1 || /[a-z]/.test(key)
  // AltGr, which some keyboards need for brackets, reports itself as Ctrl and Alt.
  const plain = event.getModifierState('AltGraph')
  const held = [
    event.altKey && !plain && 'alt',
    (event.ctrlKey || event.metaKey) && !plain && 'ctrl',
    event.shiftKey && named && 'shift',
  ]
  return [...held.filter(Boolean), key].join('+')
}

const POINTER_HELP: [string, string][] = [
  ['Right button', 'Turn about the point under the pointer'],
  ['Middle button, or Shift and right', 'Move sideways'],
  ['Wheel', 'Zoom to the pointer'],
  ['Trackpad, two fingers', 'Turn; with Shift, move sideways; pinch to zoom'],
  ['Touch', 'One finger turns, two move and zoom'],
  ['Middle click', 'Pick the block'],
  ['Drag with Place, Erase or Paint', 'Goes on over the same surface; with Shift, in a straight line'],
  ['Shift while placing', 'Keeps a chest single and a candle apart'],
]

let sheet: HTMLElement | null = null

export function toggleHelp(): void {
  if (!sheet) {
    const row = (keys: string, does: string) => h('div', { class: 'row' }, h('dt', {}, h('kbd', {}, keys)), h('dd', {}, does))
    const group = (name: string, rows: HTMLElement[]) => h('section', {}, h('h3', {}, name), h('dl', {}, ...rows))
    sheet = h(
      'div',
      { popover: 'auto', class: 'help card', 'aria-label': 'Keys and mouse' },
      h(
        'div',
        {},
        group('Mouse, trackpad, touch', POINTER_HELP.map(([keys, does]) => row(keys, does))),
        ...Object.entries(SHORTCUTS).map(([name, list]) =>
          group(name, list.map(({ keys, shown, does }) => row(shown ?? keys[0].toUpperCase(), does))),
        ),
      ),
    )
    document.body.append(sheet)
  }
  sheet.togglePopover()
}
