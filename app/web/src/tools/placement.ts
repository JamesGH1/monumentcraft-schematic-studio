/**
 * How a block turns out when it is placed: the game's own rules, from the clicked side, the spot on it, where we
 * look and what stands around. `RULES` is the list to read or extend; the rest explains its words.
 *
 * Where the game refuses because nothing holds a block up, we are only as strict as we must be to know how it
 * turns: the clicked block always counts as a hold.
 */

import { formatState, parseState, type Props, type State } from '../states.ts'
import type { Vec3 } from '../world.ts'
import {
  type Compass,
  COMPASS,
  type Direction,
  DIRECTIONS,
  heading,
  lookingOrder,
  opposite,
  step,
  turned,
} from './directions.ts'

export interface Aim {
  /** The clicked block, or empty cell under the bare ground, and the side of it that was hit. */
  cell: Vec3
  face: number
  /** Where it was hit, in world blocks. */
  point: Vec3
  yaw: number
  pitch: number
  /** Shift: a chest stays single, a candle stands beside the others. */
  sneaking?: boolean
}

export interface Placed {
  cell: Vec3
  state: string
}

/** The cells that change, the clicked-for one first; or why nothing can be placed there, for people. */
export type Outcome = { placed: Placed[] } | { why: string }

export interface Surroundings {
  /** The state at a cell now. */
  at(cell: Vec3): string
  /** Whether that whole side of the block at a cell is firm: things hang on it and fences join it. */
  firm(cell: Vec3, side: Direction): boolean
  isFullBlock(cell: Vec3): boolean
}

/** Everything a rule can go by. */
interface Spot {
  id: string
  cell: Vec3
  /** The side that was clicked. */
  clicked: Direction
  /** The block goes where the clicked one is, as with grass or water, and not beside it. */
  inPlace: boolean
  /** The upper half of a side was clicked, or an underside. */
  high: boolean
  /** The spot that was clicked, from the corner of the cell: 0 to 1. */
  within: Vec3
  heading: Compass
  /** The axis direction nearest to where we look. */
  looking: Direction
  /** All six, likeliest hold first: the clicked block, then as we look. */
  order: Direction[]
  sneaking: boolean
  around: Surroundings
  yaw: number
}

/** What a rule decides: properties, or null when the block can't be there. Those a block doesn't have are ignored. */
type Rule = (spot: Spot, props: Props) => Props | null

const isHorizontal = (direction: Direction): direction is Compass => (COMPASS as string[]).includes(direction)

const ahead: Rule = ({ heading }) => ({ facing: heading })
const towardsUs: Rule = ({ heading }) => ({ facing: opposite(heading) })
const sideways: Rule = ({ heading }) => ({ facing: turned(heading, 1) })
const asWeLook: Rule = ({ looking }) => ({ facing: looking })
const atUs: Rule = ({ looking }) => ({ facing: opposite(looking) })
const outwards: Rule = ({ clicked }) => ({ facing: clicked })
const bottomOrTop: Rule = ({ high }) => ({ half: high ? 'top' : 'bottom', type: high ? 'top' : 'bottom' })
const both =
  (...rules: Rule[]): Rule =>
  (spot, props) =>
    Object.assign({}, ...rules.map((rule) => rule(spot, props)))

/** Decides which way each block turns: the first line that fits its name. */
const RULES: [names: RegExp, rule: Rule][] = [
  [/_stairs$/, both(ahead, bottomOrTop)],
  [/_slab$/, bottomOrTop],
  [/_trapdoor$/, trapdoor],
  [/_door$/, both(ahead, hinge)],
  [/_fence_gate$|_bed$|campfire$|^decorated_pot$|^calibrated_sculk_sensor$/, ahead],
  [/chest$/, chest],
  [/anvil$/, sideways],
  [/^observer$/, asWeLook],
  [/^(dispenser|dropper|barrel)$|piston$|command_block$/, atUs],
  [/^crafter$/, crafter],
  [/^jigsaw$/, jigsaw],
  [/shulker_box$|lightning_rod$|^amethyst_cluster$|_amethyst_bud$/, outwards],
  [/^end_rod$/, endRod],
  [/^hopper$/, hopper],
  [/^bell$/, bell],
  [/^(ladder|tripwire_hook)$/, onWall],
  [/^cocoa$/, intoWall],
  [/_button$|^lever$|^grindstone$/, onAnySide],
  [/lantern$/, lantern],
  [/rail$/, alongRail],
  [/^(vine|glow_lichen|sculk_vein|resin_clump)$/, clinging],
  [/^pointed_dripstone$/, dripstone],
  [/_head$|_skull$/, ({ yaw }) => ({ rotation: sixteenth(yaw) })],
  [/_sign$|_banner$/, ({ yaw }) => ({ rotation: sixteenth(yaw + Math.PI) })],
  [/./, towardsUs],
]

/** Blocks that stand, and the name of the ones that hang on a wall in their stead. */
const ON_WALL: [standing: RegExp, hanging: string][] = [
  [/torch$/, 'wall_torch'],
  [/hanging_sign$/, 'wall_hanging_sign'],
  [/sign$/, 'wall_sign'],
  [/banner$/, 'wall_banner'],
  [/(?<!piston_)head$/, 'wall_head'],
  [/skull$/, 'wall_skull'],
  [/coral_fan$/, 'coral_wall_fan'],
]

/** Blocks that give way to another one, as the game has it. */
const GIVES_WAY = new RegExp(
  `^(${[
    '(void_|cave_)?air|water|lava|bubble_column|fire|soul_fire|light|structure_void',
    'short_grass|tall_grass|fern|large_fern|bush|dead_bush|short_dry_grass|tall_dry_grass|seagrass|tall_seagrass',
    'crimson_roots|warped_roots|nether_sprouts|hanging_roots|leaf_litter|vine|glow_lichen|sculk_vein|resin_clump',
  ].join('|')})$`,
)

/** Blocks that pile up in one cell: the property that counts them, and the most there can be. */
const PILES: Record<string, number> = {
  candles: 4,
  pickles: 4,
  eggs: 4,
  flower_amount: 4,
  segment_amount: 4,
  layers: 8,
}

const TAKEN = 'There is already a block there.'
const NO_HOLD = 'There is nothing there that would hold it.'

/** The cells that change when `block` (its default state) is placed there. Two for doors, beds and tall plants. */
export function placeBlock(block: string, aim: Aim, around: Surroundings): Outcome {
  const { id, props } = parseState(block)
  const clicked = DIRECTIONS[aim.face]
  const old = parseState(around.at(aim.cell))
  const how = { clicked, sneaking: aim.sneaking ?? false }
  const upper = aim.point[1] - aim.cell[1] > 0.5
  const inPlace = !isAir(old) && hasRoom(old, id, { ...how, inPlace: true, upper })
  const cell = inPlace ? aim.cell : step(aim.cell, clicked)
  const there = inPlace ? old : parseState(around.at(cell))
  if (!inPlace && !hasRoom(there, id, { ...how, inPlace, upper })) return { why: TAKEN }

  const looks = lookingOrder(aim.yaw, aim.pitch)
  const spot: Spot = {
    ...how,
    id: nameOf(id),
    cell,
    inPlace,
    high: clicked === 'down' || (clicked !== 'up' && upper),
    within: aim.point.map((n, i) => n - cell[i]) as Vec3,
    heading: heading(aim.yaw),
    looking: looks[0],
    order: inPlace ? looks : [opposite(clicked), ...looks.filter((d) => d !== opposite(clicked))],
    around,
    yaw: aim.yaw,
  }
  if (there.id === id) {
    const more = joining(there, spot)
    return more ? { placed: [{ cell, state: formatState(id, more) }] } : { why: NO_HOLD }
  }

  const wet = holdsWater(there)
  const settled: Props = { waterlogged: String(wet), persistent: 'true', axis: axisOf(clicked) }
  if (wet && id.endsWith('campfire')) settled['lit'] = 'false'
  const finish = (name: string, decided: Props): State => ({ id: name, props: fitting(props, { ...settled, ...decided }) })

  let state: State
  const wall = ON_WALL.find(([standing]) => standing.test(id))
  const hanging = wall && !/wall_/.test(id) ? hangOrStand(spot, id.replace(...wall)) : null
  if (hanging === null) {
    const decided = RULES.find(([names]) => names.test(spot.id))![1](spot, props)
    if (decided === null) return { why: NO_HOLD }
    state = finish(id, decided)
  } else {
    if (hanging === 'nowhere') return { why: NO_HOLD }
    if (hanging.id !== id) {
      const { rotation: _, attached: __, ...rest } = props
      state = { id: hanging.id, props: fitting({ ...rest, facing: 'north' }, { ...settled, ...hanging.props }) }
    } else state = finish(id, hanging.props)
  }

  const half = pairedWith(state, cell)
  if (half && !hasRoom(parseState(around.at(half.cell)), id, { ...how, inPlace: false, upper })) {
    return { why: 'It takes up two blocks, and there is no room for the second.' }
  }
  const placed = [{ cell, state: formatState(state.id, state.props) }]
  if (half) placed.push(half)
  placed.push(...consequences(state, spot), ...leftOver(there, cell, around))
  return { placed }
}

// room for a block

const nameOf = (id: string) => id.replace(/^minecraft:/, '')
const isAir = ({ id }: State) => /^minecraft:(void_|cave_)?air$/.test(id)
const holdsWater = ({ id, props }: State) =>
  (id === 'minecraft:water' && props['level'] === '0') ||
  /^minecraft:(tall_)?seagrass$|bubble_column$/.test(id) ||
  props['waterlogged'] === 'true'

interface How {
  clicked: Direction
  sneaking: boolean
  inPlace: boolean
  upper: boolean
}

/** Whether `id` may go into a cell where `there` is: it gives way, or takes one more of the same. */
function hasRoom({ id: there, props }: State, id: string, { clicked, sneaking, inPlace, upper }: How): boolean {
  if (there !== id) return GIVES_WAY.test(nameOf(there)) || (there === 'minecraft:snow' && props['layers'] === '1')
  if (id.endsWith('_slab')) {
    if (props['type'] === 'double') return false
    const free = props['type'] === 'bottom' ? 'up' : 'down'
    return !inPlace || clicked === free || (isHorizontal(clicked) && upper === (free === 'up'))
  }
  const pile = Object.keys(PILES).find((name) => name in props)
  if (pile === 'layers') return Number(props[pile]) < PILES[pile] && (!inPlace || clicked === 'up')
  if (pile) return !sneaking && Number(props[pile]) < PILES[pile]
  return isClinging(id) && DIRECTIONS.some((side) => props[side] === 'false')
}

/** One more of the same in a cell: a double slab, another candle, a vine on one more side. */
function joining({ id, props }: State, spot: Spot): Props | null {
  if (id.endsWith('_slab')) return { ...props, type: 'double', waterlogged: 'false' }
  const pile = Object.keys(PILES).find((name) => name in props)
  if (pile) return { ...props, [pile]: String(Number(props[pile]) + 1) }
  const more = clinging(spot, props)
  return more && { ...props, ...more }
}

const fitting = (props: Props, wanted: Props): Props =>
  Object.fromEntries(Object.entries(props).map(([name, value]) => [name, wanted[name] ?? value]))

/** Half a tall plant that gave way takes its other half along. */
function leftOver(there: State, cell: Vec3, around: Surroundings): Placed[] {
  const other = GIVES_WAY.test(nameOf(there.id)) && otherHalf(formatState(there.id, there.props), cell)
  if (!other || parseState(around.at(other)).id !== there.id) return []
  return [{ cell: other, state: holdsWater(there) ? 'minecraft:water[level=0]' : 'minecraft:air' }]
}

// hanging and standing

/** Whether something in the spot can hold on to its neighbour in that direction. */
const holds = ({ inPlace, clicked, cell, around }: Spot, direction: Direction) =>
  (!inPlace && direction === opposite(clicked)) || around.firm(step(cell, direction), opposite(direction))

const firstHold = (spot: Spot, where: (direction: Direction) => boolean): Direction | undefined =>
  spot.order.find((direction) => where(direction) && holds(spot, direction))

function hangOrStand(spot: Spot, onWall: string): State | 'nowhere' {
  const standing = `minecraft:${spot.id}`
  if (spot.id.endsWith('hanging_sign')) return hangingSign(spot, standing, onWall)
  const hold = firstHold(spot, (direction) => direction !== 'up')
  if (hold === undefined) return 'nowhere'
  if (hold !== 'down') return { id: onWall, props: { facing: opposite(hold) } }
  return { id: standing, props: RULES.find(([names]) => names.test(spot.id))![1](spot, {}) ?? {} }
}

/** On a wall it sticks out sideways, on its own arm. Under a block it hangs from two chains, or from one point. */
function hangingSign(spot: Spot, ceiling: string, onWall: string): State | 'nowhere' {
  const { order, clicked, cell, around, sneaking, yaw } = spot
  for (const direction of order) {
    if (direction === 'up' && holds(spot, 'up')) {
      const above = parseState(around.at(step(cell, 'up')))
      const inLine = above.id.endsWith('hanging_sign') && !sneaking && liesAlong(above.props, spot.heading)
      const attached = sneaking || !(inLine || around.firm(step(cell, 'up'), 'down'))
      const facing = attached ? yaw + Math.PI : (COMPASS.indexOf(spot.heading) * Math.PI) / 2 + Math.PI
      return { id: ceiling, props: { attached: String(attached), rotation: sixteenth(facing) } }
    }
    if (direction !== 'up' && direction !== 'down') {
      const across = (side: Direction) => axisOf(side) !== axisOf(clicked)
      const facing = order.find((side) => isHorizontal(side) && across(side) && besideWall(spot, side))
      if (facing) return { id: onWall, props: { facing: opposite(facing) } }
    }
  }
  return 'nowhere'
}

const besideWall = (spot: Spot, facing: Direction) =>
  [1, 3].some((quarters) => {
    const side = turned(facing as Compass, quarters)
    const beside = parseState(spot.around.at(step(spot.cell, side)))
    if (beside.id.endsWith('wall_hanging_sign')) return axisOf(beside.props['facing'] as Direction) === axisOf(facing)
    return holds(spot, side)
  })

const liesAlong = ({ facing, rotation }: Props, way: Compass) =>
  facing ? axisOf(facing as Direction) === axisOf(way) : Number(rotation) % 8 === (axisOf(way) === 'z' ? 0 : 4)

// single rules

function trapdoor({ clicked, inPlace, high, heading }: Spot): Props {
  const onSide = isHorizontal(clicked) && !inPlace
  const half = onSide ? high : clicked !== 'up'
  return { facing: onSide ? clicked : opposite(heading), half: half ? 'top' : 'bottom' }
}

/** Away from a full wall and towards another door; between the two, on the side that was clicked. */
function hinge({ cell, heading, within: [x, , z], around }: Spot): Props {
  const beside = (quarters: number) => {
    const low = step(cell, turned(heading, quarters))
    const full = [low, step(low, 'up')].filter((at) => around.isFullBlock(at)).length
    const { id, props } = parseState(around.at(low))
    return { full, door: id.endsWith('_door') && props['half'] === 'lower' }
  }
  const [left, right] = [beside(-1), beside(1)]
  const balance = right.full - left.full
  if ((left.door && !right.door) || balance > 0) return { hinge: 'right' }
  if ((right.door && !left.door) || balance < 0) return { hinge: 'left' }
  const onRight = { north: x > 0.5, south: x < 0.5, east: z > 0.5, west: z < 0.5 }[heading]
  return { hinge: onRight ? 'right' : 'left' }
}

/** A single chest beside another single one that faces the same way becomes its other half; not with Shift. */
function chest(spot: Spot): Props {
  const { cell, clicked, heading, sneaking } = spot
  const facing = opposite(heading)
  const partner = (side: Direction) => {
    const { id, props } = parseState(spot.around.at(step(cell, side)))
    return id === `minecraft:${spot.id}` && props['type'] === 'single' ? (props['facing'] as Compass) : null
  }
  if (sneaking) {
    // Held against the side of a chest, Shift joins just that one.
    const his = isHorizontal(clicked) ? partner(opposite(clicked)) : null
    if (his === null || axisOf(his) === axisOf(clicked)) return { facing, type: 'single' }
    return { facing: his, type: turned(his, -1) === opposite(clicked) ? 'right' : 'left' }
  }
  if (partner(turned(facing, 1)) === facing) return { facing, type: 'left' }
  return { facing, type: partner(turned(facing, -1)) === facing ? 'right' : 'single' }
}

function crafter({ looking, heading }: Spot): Props {
  const front = opposite(looking)
  const top = front === 'down' ? opposite(heading) : front === 'up' ? heading : 'up'
  return { orientation: `${front}_${top}` }
}

function jigsaw({ clicked, heading }: Spot): Props {
  return { orientation: `${clicked}_${isHorizontal(clicked) ? 'up' : opposite(heading)}` }
}

/** Out of the clicked side; on the tip of another end rod, turned round. */
function endRod({ clicked, cell, around }: Spot): Props {
  const { id, props } = parseState(around.at(step(cell, opposite(clicked))))
  return { facing: id === 'minecraft:end_rod' && props['facing'] === clicked ? opposite(clicked) : clicked }
}

function hopper({ clicked }: Spot): Props {
  return { facing: isHorizontal(clicked) ? opposite(clicked) : 'down' }
}

function bell(spot: Spot): Props {
  const { clicked, heading, cell, around } = spot
  if (!isHorizontal(clicked)) return { facing: heading, attachment: clicked === 'down' ? 'ceiling' : 'floor' }
  const between = around.firm(step(cell, clicked), opposite(clicked)) && holds(spot, opposite(clicked))
  return { facing: opposite(clicked), attachment: between ? 'double_wall' : 'single_wall' }
}

function onWall(spot: Spot): Props | null {
  const hold = firstHold(spot, isHorizontal)
  return hold ? { facing: opposite(hold) } : null
}

function intoWall(spot: Spot): Props | null {
  const hold = firstHold(spot, isHorizontal)
  return hold ? { facing: hold } : null
}

function onAnySide(spot: Spot): Props | null {
  const hold = firstHold(spot, () => true)
  if (hold === undefined) return null
  if (isHorizontal(hold)) return { face: 'wall', facing: opposite(hold) }
  return { face: hold === 'up' ? 'ceiling' : 'floor', facing: spot.heading }
}

function lantern(spot: Spot): Props | null {
  const hold = firstHold(spot, (direction) => !isHorizontal(direction))
  // On the side of a block it would drop; here it stands.
  return { hanging: String(hold === 'up') }
}

function alongRail({ heading }: Spot): Props {
  return { shape: axisOf(heading) === 'z' ? 'north_south' : 'east_west' }
}

const isClinging = (id: string) => /:(vine|glow_lichen|sculk_vein|resin_clump)$/.test(id)

/** On the first side that is free and can hold it. */
function clinging(spot: Spot, props: Props): Props | null {
  const side = firstHold(spot, (direction) => props[direction] === 'false')
  return side ? { [side]: 'true' } : null
}

// pointed dripstone: a column that is thick at its root and thin at its tip

function dripstone(spot: Spot): Props | null {
  const looked = opposite(spot.order.find((direction) => !isHorizontal(direction))!)
  const grows = (tip: Direction) =>
    holds(spot, opposite(tip)) || isDripstone(spot.around.at(step(spot.cell, opposite(tip))), tip)
  const tip = [looked, opposite(looked)].find(grows)
  if (!tip) return null
  return { vertical_direction: tip, thickness: thicknessOf(spot.cell, tip, !spot.sneaking, spot.around.at) }
}

function isDripstone(state: string, tip: Direction): boolean {
  const { id, props } = parseState(state)
  return id === 'minecraft:pointed_dripstone' && props['vertical_direction'] === tip
}

function thicknessOf(cell: Vec3, tip: Direction, merges: boolean, at: Surroundings['at']): string {
  const front = at(step(cell, tip))
  const { thickness } = parseState(front).props
  if (isDripstone(front, opposite(tip))) return merges || thickness === 'tip_merge' ? 'tip_merge' : 'tip'
  if (!isDripstone(front, tip)) return 'tip'
  if (thickness === 'tip' || thickness === 'tip_merge') return 'frustum'
  return isDripstone(at(step(cell, opposite(tip))), tip) ? 'middle' : 'base'
}

// what else changes

/** The blocks beside it that take a new shape because of it. */
function consequences(state: State, { cell, around }: Spot): Placed[] {
  if (state.props['type'] === 'left' || state.props['type'] === 'right') {
    const partner = chestPartner(state, cell)
    const { id, props } = parseState(around.at(partner))
    const type = state.props['type'] === 'left' ? 'right' : 'left'
    return [{ cell: partner, state: formatState(id, { ...props, type }) }]
  }
  if (state.id !== 'minecraft:pointed_dripstone') return []
  const now = new Map([[String(cell), formatState(state.id, state.props)]])
  const at = (where: Vec3) => now.get(String(where)) ?? around.at(where)
  const tip = state.props['vertical_direction'] as Direction
  const change = (where: Vec3, way: Direction) => {
    const { id, props } = parseState(at(where))
    const next = formatState(id, { ...props, thickness: thicknessOf(where, way, false, at) })
    if (next === at(where)) return false
    now.set(String(where), next)
    return true
  }
  const front = step(cell, tip)
  if (isDripstone(at(front), opposite(tip))) change(front, opposite(tip))
  for (let behind = step(cell, opposite(tip)); isDripstone(at(behind), tip); behind = step(behind, opposite(tip))) {
    if (!change(behind, tip)) break
  }
  return [...now].slice(1).map(([where, next]) => ({ cell: where.split(',').map(Number) as Vec3, state: next }))
}

function pairedWith({ id, props }: State, cell: Vec3): Placed | null {
  if (props['half'] === 'lower') return { cell: step(cell, 'up'), state: formatState(id, { ...props, half: 'upper' }) }
  if (props['part'] !== 'foot') return null
  return { cell: step(cell, props['facing'] as Direction), state: formatState(id, { ...props, part: 'head' }) }
}

/** Where the other half of a door, tall plant or bed stands, or null for whole blocks. */
export function otherHalf(state: string, cell: Vec3): Vec3 | null {
  const { props } = parseState(state)
  if (props['half'] === 'lower') return step(cell, 'up')
  if (props['half'] === 'upper') return step(cell, 'down')
  if (props['part'] === 'foot') return step(cell, props['facing'] as Direction)
  if (props['part'] === 'head') return step(cell, opposite(props['facing'] as Direction))
  return null
}

const chestPartner = ({ props }: State, cell: Vec3): Vec3 =>
  step(cell, turned(props['facing'] as Compass, props['type'] === 'left' ? 1 : -1))

/** The chest that is left single when its other half goes away, or null. */
export function widowed(state: string, cell: Vec3, around: Surroundings): Placed | null {
  const chest = parseState(state)
  if (!chest.id.endsWith('chest') || !/^(left|right)$/.test(chest.props['type'] ?? '')) return null
  const partner = chestPartner(chest, cell)
  const { id, props } = parseState(around.at(partner))
  return id === chest.id ? { cell: partner, state: formatState(id, { ...props, type: 'single' }) } : null
}

const axisOf = (direction: Direction) => ['y', 'z', 'x'][DIRECTIONS.indexOf(direction) >> 1]

/** Our yaw is clockwise from north, the game's `rotation` too but from south. */
const sixteenth = (yaw: number) => String((Math.round((yaw + Math.PI) / (Math.PI / 8)) + 32) & 15)
