/**
 * How fences, panes, walls, gates and stairs join what is around them, for the blocks one is placing right now.
 * The server decides in the end, by the same rules and exact shapes; this is so that a ghost or a half-drawn
 * row looks right in the same frame, without asking. Where a shape is unusual it may differ until the answer.
 */

import { formatState, parseState, type Props } from '../states.ts'
import type { Vec3 } from '../world.ts'
import { type Compass, COMPASS, opposite, step, turned } from './directions.ts'
import type { Surroundings } from './placement.ts'

type Family = 'fence' | 'pane' | 'wall'

/** `state` as it joins its neighbours; `derived` are the properties they decide. */
export function joined(state: string, derived: readonly string[], cell: Vec3, around: Surroundings): string {
  if (derived.length === 0) return state
  const { id, props } = parseState(state)
  if (derived.includes('shape')) return formatState(id, { ...props, shape: stairShape(state, cell, around) })
  if (derived.includes('in_wall')) return formatState(id, { ...props, in_wall: String(standsInWall(props, cell, around)) })
  const family: Family = derived.includes('up') ? 'wall' : isFence(id) ? 'fence' : 'pane'
  const sides = COMPASS.map((side) => joins(family, id, side, cell, around))
  if (family === 'wall') return formatState(id, { ...props, ...wallShape(sides, cell, around) })
  return formatState(id, { ...props, ...Object.fromEntries(COMPASS.map((side, i) => [side, String(sides[i])])) })
}

const isFence = (id: string) => id.endsWith('_fence')
const isPane = (id: string) => /_(pane|bars)$/.test(id)
const isWall = (id: string) => id.endsWith('_wall')
/** Firm, but nothing joins them. */
const NEVER_JOINED = /leaves$|:(carved_)?pumpkin$|jack_o_lantern$|:melon$|shulker_box$|:barrier$/

function joins(family: Family, id: string, side: Compass, cell: Vec3, around: Surroundings): boolean {
  const beside = step(cell, side)
  const { id: other, props } = parseState(around.at(beside))
  if (family === 'fence' ? isFence(other) : isPane(other) || isWall(other)) {
    // Nether brick fences and wooden ones keep to themselves.
    return family !== 'fence' || id.includes('nether_brick') === other.includes('nether_brick')
  }
  if (other.endsWith('_fence_gate')) return family !== 'pane' && crosses(props['facing'] as Compass, side)
  return !NEVER_JOINED.test(other) && around.firm(beside, opposite(side))
}

const crosses = (a: Compass, b: Compass) => (COMPASS.indexOf(a) - COMPASS.indexOf(b)) % 2 !== 0

const standsInWall = ({ facing }: Props, cell: Vec3, around: Surroundings) =>
  [1, -1].some((quarters) => isWall(parseState(around.at(step(cell, turned(facing as Compass, quarters)))).id))

/** A side is tall under something that rests on it. The post is up at ends and corners, and to carry another post. */
function wallShape(sides: boolean[], cell: Vec3, around: Surroundings): Props {
  const over = step(cell, 'up')
  const above = parseState(around.at(over))
  const covered = around.firm(over, 'down')
  const heights = sides.map((joins, i) => {
    const rests = covered || (isWall(above.id) && above.props[COMPASS[i]] !== 'none')
    return joins ? (rests ? 'tall' : 'low') : 'none'
  })
  const [north, east, south, west] = heights
  const straight = sides[0] === sides[2] && sides[1] === sides[3] && sides.includes(true)
  const tallRun = (north === 'tall' && south === 'tall') || (east === 'tall' && west === 'tall')
  const up = !straight || above.props['up'] === 'true' || (covered && !tallRun)
  return { north, east, south, west, up: String(up) }
}

/** A corner with crossing stairs behind (outer) or in front (inner), unless the row goes straight on. */
function stairShape(state: string, cell: Vec3, around: Surroundings): string {
  const stairsAt = (where: Vec3) => {
    const { id, props } = parseState(around.at(where))
    return id.endsWith('_stairs') ? { facing: props['facing'] as Compass, half: props['half'] } : null
  }
  const { facing, half } = parseState(state).props as { facing: Compass; half: string }
  const corner = (side: Compass, blocker: (other: Compass) => Compass) => {
    const other = stairsAt(step(cell, side))
    if (!other || other.half !== half || !crosses(other.facing, facing)) return null
    const next = stairsAt(step(cell, blocker(other.facing)))
    if (next && next.facing === facing && next.half === half) return null
    return other.facing === turned(facing, -1) ? 'left' : 'right'
  }
  const outer = corner(facing, opposite)
  if (outer) return `outer_${outer}`
  const inner = corner(opposite(facing), (other) => other)
  return inner ? `inner_${inner}` : 'straight'
}
