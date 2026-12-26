/** Erasing and painting over: what happens to things that stand in two blocks, and what a new material keeps. */

import { formatState, parseState, type State } from '../states.ts'
import type { Vec3 } from '../world.ts'
import { otherHalf, type Outcome, type Placed, type Surroundings, widowed } from './placement.ts'

const AIR = 'minecraft:air'
/** The only blocks that can face up or down. */
const FACES_ANYWHERE = /shulker_box$|_rod$|cluster$|_bud$|piston$|dispenser$|dropper$|barrel$|command_block$|observer$/

/** Whole things go: both halves of a door. A double chest leaves a single one. */
export function erased(state: string, cell: Vec3, around: Surroundings): Placed[] {
  const left = widowed(state, cell, around)
  return [
    ...[cell, ...halves(state, cell, around)].map((at) => ({ cell: at, state: AIR })),
    ...(left ? [left] : []),
  ]
}

/** The new block, turned like the old one when they are of the same make: stairs for stairs, a door for a door. */
export function repainted(block: string, old: string, cell: Vec3, around: Surroundings): Outcome {
  const [to, from] = [parseState(block), parseState(old)]
  const partner = widowed(old, cell, around)
  const others = halves(old, cell, around)
  if (sameMake(to, from)) {
    const all = [cell, ...others, ...(partner ? [partner.cell] : [])]
    return { placed: all.map((at) => ({ cell: at, state: formatState(to.id, parseState(around.at(at)).props) })) }
  }
  if (otherHalf(block, cell)) return { why: 'It takes up two blocks, so it can only be painted over its like. Use Place.' }
  return { placed: [...[cell, ...others].map((at) => ({ cell: at, state: block })), ...(partner ? [partner] : [])] }
}

function halves(state: string, cell: Vec3, around: Surroundings): Vec3[] {
  const other = otherHalf(state, cell)
  return other && parseState(around.at(other)).id === parseState(state).id ? [other] : []
}

function sameMake(to: State, from: State): boolean {
  const names = ({ props }: State) => Object.keys(props).sort().join()
  if (names(to) !== names(from)) return false
  return !/^(up|down)$/.test(from.props['facing'] ?? '') || FACES_ANYWHERE.test(to.id)
}
