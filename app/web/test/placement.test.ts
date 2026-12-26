import assert from 'node:assert/strict'
import { test } from 'node:test'
import { formatState, parseState, valueOf } from '../src/states.ts'
import { type Compass, COMPASS, type Direction, DIRECTIONS, opposite } from '../src/tools/directions.ts'
import { joined } from '../src/tools/joins.ts'
import { type Aim, otherHalf, type Outcome, placeBlock, type Surroundings } from '../src/tools/placement.ts'
import { erased, repainted } from '../src/tools/reworking.ts'
import type { Vec3 } from '../src/world.ts'

/** A world of a few blocks by cell. Anything called stone, planks or glass is full and firm. */
function world(blocks: Record<string, string> = {}): Surroundings {
  const at = (cell: Vec3) => blocks[cell.join(' ')] ?? 'minecraft:air'
  const full = (cell: Vec3) => /stone$|planks$|glass$/.test(at(cell))
  return { at, firm: full, isFullBlock: full }
}

/** A click on a side of the stone at 0 0 0, low down on it, looking that way and a little down. */
function click(side: Direction, looking: Compass, more: Partial<Aim> = {}): Aim {
  const yaw = COMPASS.indexOf(looking) * (Math.PI / 2)
  return { cell: [0, 0, 0], face: DIRECTIONS.indexOf(side), point: [0.5, 0.2, 0.5], yaw, pitch: -0.3, ...more }
}

const STONE = { '0 0 0': 'minecraft:stone' }

function place(block: string, aim: Aim, around: Record<string, string> = {}): Record<string, string> {
  const outcome = placeBlock(`minecraft:${block}`, aim, world({ ...STONE, ...around }))
  if ('why' in outcome) return { why: outcome.why }
  return Object.fromEntries(outcome.placed.map(({ cell, state }) => [cell.join(' '), state.replace('minecraft:', '')]))
}

/** Just the properties asked about, of the first block placed. */
function props(block: string, aim: Aim, names: string, around: Record<string, string> = {}): string {
  const [state] = Object.values(place(block, aim, around))
  const { id, props } = parseState(state)
  return names.split(' ').map((name) => (name === 'id' ? id : (props[name] ?? '-'))).join(' ')
}

const DRY = 'waterlogged=false'
/** The clicked side, where we look, and what the named properties must be. */
type Case = [side: Direction, looking: Compass, expected: string]

const TABLE: [block: string, names: string, cases: Case[]][] = [
  ['oak_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]', 'facing half', [
    ['up', 'east', 'east bottom'], ['down', 'east', 'east top'], ['south', 'north', 'north bottom'],
  ]],
  ['oak_log[axis=y]', 'axis', [['up', 'north', 'y'], ['north', 'south', 'z'], ['east', 'west', 'x']]],
  ['furnace[facing=north,lit=false]', 'facing lit', [['up', 'north', 'south false'], ['east', 'west', 'east false']]],
  ['anvil[facing=north]', 'facing', [['up', 'north', 'east'], ['up', 'west', 'north']]],
  ['hopper[enabled=true,facing=down]', 'facing', [
    ['up', 'north', 'down'], ['down', 'north', 'down'], ['north', 'south', 'south'], ['west', 'east', 'east'],
  ]],
  ['white_shulker_box[facing=up]', 'facing', [['up', 'north', 'up'], ['down', 'north', 'down'], ['west', 'east', 'west']]],
  ['end_rod[facing=up]', 'facing', [['up', 'north', 'up'], ['south', 'north', 'south']]],
  ['observer[facing=south,powered=false]', 'facing', [['up', 'north', 'north'], ['up', 'east', 'east']]],
  ['piston[extended=false,facing=north]', 'facing', [['up', 'north', 'south'], ['up', 'east', 'west']]],
  ['crafter[crafting=false,orientation=north_up,triggered=false]', 'orientation', [
    ['up', 'north', 'south_up'], ['west', 'east', 'west_up'],
  ]],
  ['jigsaw[orientation=north_up]', 'orientation', [['up', 'north', 'up_south'], ['east', 'west', 'east_up']]],
  ['calibrated_sculk_sensor[facing=north,power=0,sculk_sensor_phase=inactive,waterlogged=false]', 'facing', [
    ['up', 'north', 'north'], ['up', 'west', 'west'],
  ]],
  ['bell[attachment=floor,facing=north,powered=false]', 'attachment facing', [
    ['up', 'east', 'floor east'], ['down', 'east', 'ceiling east'], ['south', 'north', 'single_wall north'],
  ]],
  ['stone_button[face=wall,facing=north,powered=false]', 'face facing', [
    ['up', 'east', 'floor east'], ['down', 'east', 'ceiling east'], ['east', 'west', 'wall east'],
  ]],
  ['lever[face=wall,facing=north,powered=false]', 'face facing', [
    ['up', 'south', 'floor south'], ['north', 'south', 'wall north'],
  ]],
  [`ladder[facing=north,${DRY}]`, 'facing', [['south', 'north', 'south'], ['west', 'east', 'west']]],
  ['cocoa[age=0,facing=north]', 'facing', [['south', 'north', 'north'], ['east', 'west', 'west']]],
  [`lantern[hanging=false,${DRY}]`, 'hanging', [['up', 'north', 'false'], ['down', 'north', 'true'], ['south', 'north', 'false']]],
  ['torch', 'id facing', [['up', 'north', 'torch -'], ['south', 'north', 'wall_torch south']]],
  ['redstone_torch[lit=true]', 'id facing lit', [['east', 'west', 'redstone_wall_torch east true']]],
  [`oak_sign[rotation=0,${DRY}]`, 'id rotation facing', [
    ['up', 'north', 'oak_sign 0 -'], ['up', 'east', 'oak_sign 4 -'], ['south', 'north', 'oak_wall_sign - south'],
  ]],
  ['white_banner[rotation=8]', 'id rotation facing', [['up', 'south', 'white_banner 8 -'], ['west', 'east', 'white_wall_banner - west']]],
  ['player_head[powered=false,rotation=0]', 'id rotation facing', [
    ['up', 'north', 'player_head 8 -'], ['north', 'south', 'player_wall_head - north'],
  ]],
  [`oak_hanging_sign[attached=false,rotation=8,${DRY}]`, 'id attached rotation facing', [
    // Under a full block it hangs from two chains, square to it. On a wall it sticks out sideways.
    ['down', 'north', 'oak_hanging_sign false 0 -'], ['east', 'north', 'oak_wall_hanging_sign - - south'],
  ]],
  ['vine[east=false,north=false,south=false,up=false,west=false]', 'north up west', [
    ['south', 'north', 'true false false'], ['down', 'north', 'false true false'], ['east', 'west', 'false false true'],
  ]],
  ...['glow_lichen', 'sculk_vein', 'resin_clump'].map((block): (typeof TABLE)[number] => [
    `${block}[down=false,east=false,north=false,south=false,up=false,${DRY},west=false]`, 'down up east',
    [['up', 'north', 'true false false'], ['down', 'north', 'false true false'], ['west', 'east', 'false false true']],
  ]),
  [`pointed_dripstone[thickness=tip,vertical_direction=up,${DRY}]`, 'vertical_direction thickness', [
    ['up', 'north', 'up tip'], ['down', 'north', 'down tip'],
  ]],
  ['rail[shape=north_south,waterlogged=false]', 'shape', [['up', 'south', 'north_south'], ['up', 'west', 'east_west']]],
  [`oak_trapdoor[facing=north,half=bottom,open=false,powered=false,${DRY}]`, 'facing half', [
    ['up', 'north', 'south bottom'], ['down', 'north', 'south top'], ['east', 'west', 'east bottom'],
  ]],
  ['pink_petals[facing=north,flower_amount=1]', 'facing flower_amount', [['up', 'east', 'west 1']]],
  ['oak_leaves[distance=7,persistent=false,waterlogged=false]', 'persistent', [['up', 'north', 'true']]],
]

for (const [block, names, cases] of TABLE) {
  test(`${block.split('[')[0]} turns as in the game`, () => {
    for (const [side, looking, expected] of cases) {
      const aim = click(side, looking)
      assert.equal(props(block, aim, names), expected, `on ${side}, looking ${looking}`)
    }
  })
}

test('looking steeply up or down turns what can face that way', () => {
  const [down, up] = [{ pitch: -1.2 }, { pitch: 1.2 }]
  assert.equal(props('piston[extended=false,facing=north]', click('up', 'north', down), 'facing'), 'up')
  assert.equal(props('observer[facing=south,powered=false]', click('up', 'north', down), 'facing'), 'down')
  const crafter = 'crafter[crafting=false,orientation=north_up,triggered=false]'
  assert.equal(props(crafter, click('up', 'east', down), 'orientation'), 'up_east')
  assert.equal(props(crafter, click('down', 'east', up), 'orientation'), 'down_west')
})

test('things that hang are only refused where nothing can hold them', () => {
  assert.match(place(`ladder[facing=north,${DRY}]`, click('up', 'north'))['why'], /hold/)
  const wallBehind = { '0 1 -1': 'minecraft:stone' }
  assert.equal(props(`ladder[facing=north,${DRY}]`, click('up', 'north'), 'facing', wallBehind), 'south')
  assert.match(place('torch', click('down', 'north'))['why'], /hold/)
})

test('a bell between two walls hangs on both', () => {
  const bell = 'bell[attachment=floor,facing=north,powered=false]'
  assert.equal(props(bell, click('south', 'north'), 'attachment', { '0 0 2': 'minecraft:stone' }), 'double_wall')
})

const CHEST = 'chest[facing=north,type=single,waterlogged=false]'
const chestAt = (facing: Compass, type = 'single') => `minecraft:${CHEST.replace('north', facing).replace('single', type)}`

test('two single chests side by side join, unless Shift is held', () => {
  // We look north, so chests face south; the new one lands to the east of the old one, which is on its left.
  const beside = { '1 0 0': 'minecraft:stone', '0 1 0': chestAt('south') }
  const aim = click('up', 'north', { cell: [1, 0, 0] })
  assert.deepEqual(Object.keys(place(CHEST, aim, beside)), ['1 1 0', '0 1 0'])
  assert.match(place(CHEST, aim, beside)['1 1 0'], /type=left/)
  assert.match(place(CHEST, aim, beside)['0 1 0'], /type=right/)
  const alone = (around: Record<string, string>, more: Partial<Aim> = {}) =>
    assert.match(Object.values(place(CHEST, { ...aim, ...more }, { ...beside, ...around })).join(), /^\S*type=single\S*$/)
  alone({}, { sneaking: true })
  alone({ '0 1 0': chestAt('south', 'left') })
  alone({ '0 1 0': chestAt('east') })
  alone({ '0 1 0': chestAt('south').replace('chest', 'trapped_chest') })
})

test('Shift against the side of a chest joins just that one', () => {
  const placed = place(CHEST, click('east', 'west', { sneaking: true }), { '0 0 0': chestAt('south') })
  assert.match(placed['1 0 0'], /facing=south,type=left/)
  assert.match(placed['0 0 0'], /type=right/)
})

test('erasing half a double chest leaves a single one', () => {
  const around = world({ '0 0 0': chestAt('south', 'right'), '1 0 0': chestAt('south', 'left') })
  assert.deepEqual(erased(chestAt('south', 'left'), [1, 0, 0], around), [
    { cell: [1, 0, 0], state: 'minecraft:air' },
    { cell: [0, 0, 0], state: chestAt('south', 'single') },
  ])
})

const DOOR = 'oak_door[facing=north,half=lower,hinge=left,open=false,powered=false]'
const hinge = (around: Record<string, string>, x = 0.2) =>
  props(DOOR, click('up', 'north', { point: [x, 1, 0.5] }), 'hinge', around)

test('doors choose their hinge like the game', () => {
  assert.equal(hinge({}, 0.2), 'left')
  assert.equal(hinge({}, 0.8), 'right')
  // The hinge goes to the side with the wall, and away from another door.
  assert.equal(hinge({ '-1 1 0': 'minecraft:stone' }, 0.8), 'left')
  assert.equal(hinge({ '1 1 0': 'minecraft:stone' }, 0.2), 'right')
  assert.equal(hinge({ '-1 1 0': `minecraft:${DOOR}` }, 0.2), 'right')
  assert.equal(hinge({ '1 1 0': `minecraft:${DOOR}` }, 0.8), 'left')
})

test('doors and beds take two cells or none', () => {
  const lower = `minecraft:${place(DOOR, click('up', 'north'))['0 1 0']}`
  assert.deepEqual(Object.keys(place(DOOR, click('up', 'north'))), ['0 1 0', '0 2 0'])
  assert.deepEqual(otherHalf(lower, [0, 1, 0]), [0, 2, 0])
  assert.match(place(DOOR, click('up', 'north'), { '0 2 0': 'minecraft:stone' })['why'], /two blocks/)
  const bed = 'red_bed[facing=north,occupied=false,part=foot]'
  assert.deepEqual(Object.keys(place(bed, click('up', 'east'))), ['0 1 0', '1 1 0'])
})

test('slabs: halves by where one clicks, and two make a double', () => {
  const slab = (type: string) => `oak_slab[type=${type},waterlogged=false]`
  const on = (type: string, side: Direction, height: number) =>
    place(slab('bottom'), click(side, 'north', { point: [0.5, height, 0.5] }), { '0 0 0': `minecraft:${slab(type)}` })
  assert.deepEqual(place(slab('bottom'), click('east', 'west', { point: [1, 0.9, 0.5] })), { '1 0 0': slab('top') })
  assert.deepEqual(on('bottom', 'up', 0.5), { '0 0 0': slab('double') })
  assert.deepEqual(on('top', 'down', 0.5), { '0 0 0': slab('double') })
  assert.deepEqual(on('top', 'up', 1), { '0 1 0': slab('bottom') })
  assert.deepEqual(on('bottom', 'south', 0.3), { '0 0 1': slab('bottom') })
})

test('candles, pickles, eggs, petals and snow pile up to their most', () => {
  for (const [block, name, most] of [
    [`red_candle[candles=1,lit=false,${DRY}]`, 'candles', 4],
    ['sea_pickle[pickles=1,waterlogged=false]', 'pickles', 4],
    ['turtle_egg[eggs=1,hatch=0]', 'eggs', 4],
    ['pink_petals[facing=north,flower_amount=1]', 'flower_amount', 4],
    ['leaf_litter[facing=north,segment_amount=1]', 'segment_amount', 4],
    ['snow[layers=1]', 'layers', 8],
  ] as const) {
    const holding = (n: number) => ({ '0 0 0': `minecraft:${block.replace(`${name}=1`, `${name}=${n}`)}` })
    assert.deepEqual(place(block, click('up', 'north'), holding(2)), { '0 0 0': block.replace(`${name}=1`, `${name}=3`) })
    assert.deepEqual(Object.keys(place(block, click('up', 'north'), holding(most))), ['0 1 0'], block)
  }
  const candle = { '0 0 0': `minecraft:red_candle[candles=1,lit=false,${DRY}]` }
  const apart = place(`red_candle[candles=1,lit=false,${DRY}]`, click('east', 'west', { sneaking: true }), candle)
  assert.deepEqual(Object.keys(apart), ['1 0 0'])
})

test('a second vine in a cell clings to the next side', () => {
  const vine = 'vine[east=false,north=true,south=false,up=false,west=false]'
  const around = { '0 0 0': `minecraft:${vine}`, '0 0 -1': 'minecraft:stone', '1 0 0': 'minecraft:stone' }
  const placed = place(vine.replace('true', 'false'), click('south', 'north'), around)
  assert.deepEqual(placed, { '0 0 0': vine.replace('east=false', 'east=true') })
})

test('dripstone grows from its root: tip, frustum, middle, base', () => {
  const part = (thickness: string, way = 'down') => `minecraft:pointed_dripstone[thickness=${thickness},vertical_direction=${way},${DRY}]`
  const around = { '0 0 0': part('tip'), '0 1 0': part('frustum'), '0 2 0': part('base'), '0 3 0': 'minecraft:stone' }
  const placed = place(part('tip', 'up').slice(10), click('down', 'north'), around)
  assert.deepEqual(Object.entries(placed).map(([cell, state]) => [cell, parseState(state).props['thickness']]), [
    ['0 -1 0', 'tip'], ['0 0 0', 'frustum'], ['0 1 0', 'middle'],
  ])
  const meeting = { '0 2 0': part('tip'), '0 3 0': 'minecraft:stone' }
  const merged = place(part('tip', 'up').slice(10), click('up', 'north'), meeting)
  assert.match(merged['0 1 0'], /tip_merge,vertical_direction=up/)
  assert.match(merged['0 2 0'], /tip_merge,vertical_direction=down/)
})

test('into water it holds the water, and grass gives way whole', () => {
  const water = { '0 0 0': 'minecraft:water[level=0]' }
  assert.deepEqual(place(`oak_fence[east=false,${DRY}]`, click('up', 'north'), water), { '0 0 0': 'oak_fence[east=false,waterlogged=true]' })
  const fire = `campfire[facing=north,lit=true,signal_fire=false,${DRY}]`
  assert.equal(props(fire, click('up', 'north'), 'lit waterlogged', { '0 1 0': 'minecraft:water[level=0]' }), 'false true')
  assert.equal(props(`oak_fence[${DRY}]`, click('up', 'north'), 'waterlogged', { '0 1 0': 'minecraft:water[level=3]' }), 'false')
  assert.equal(props('brain_coral_fan[waterlogged=true]', click('up', 'north'), 'waterlogged'), 'false')
  const grass = { '0 0 0': 'minecraft:tall_grass[half=upper]', '0 -1 0': 'minecraft:tall_grass[half=lower]' }
  assert.deepEqual(place('poppy', click('up', 'north'), grass), { '0 0 0': 'poppy', '0 -1 0': 'air' })
})

test('a block in the way is never replaced, and one hears of it', () => {
  assert.match(place('dirt', click('up', 'north'), { '0 1 0': 'minecraft:oak_planks' })['why'], /already a block/)
})

test('painting keeps how a thing is turned, and never splits a door', () => {
  const lower = `minecraft:${DOOR.replace('hinge=left', 'hinge=right')}`
  const around = world({ '0 0 0': lower, '0 1 0': lower.replace('lower', 'upper') })
  const paint = (block: string): Outcome => repainted(`minecraft:${block}`, lower, [0, 0, 0], around)
  const states = (outcome: Outcome) => ('placed' in outcome ? outcome.placed.map(({ cell, state }) => `${cell} ${state}`) : outcome.why)
  assert.deepEqual(states(paint(DOOR.replace('oak', 'birch'))), [
    `0,0,0 ${lower.replace('oak', 'birch')}`, `0,1,0 ${lower.replace('oak', 'birch').replace('lower', 'upper')}`,
  ])
  assert.deepEqual(states(paint('stone')), ['0,0,0 minecraft:stone', '0,1,0 minecraft:stone'])
  assert.match(String(states(repainted(`minecraft:${DOOR}`, 'minecraft:stone', [0, 0, 0], world(STONE)))), /Use Place/)
  assert.deepEqual(erased(lower, [0, 0, 0], around).map(({ cell }) => String(cell)), ['0,0,0', '0,1,0'])
  // A block that can't lie on its side doesn't take that over.
  const sideways = states(repainted('minecraft:carved_pumpkin[facing=north]', 'minecraft:end_rod[facing=up]', [0, 0, 0], world()))
  assert.deepEqual(sideways, ['0,0,0 minecraft:carved_pumpkin[facing=north]'])
})

const SIDES = ['east', 'north', 'south', 'west']
const JOINS: [what: string, block: string, derived: string[], around: Record<string, string>, expected: string][] = [
  ['fence to fence, stone, a gate in line; not to leaves, nor to nether brick', 'oak_fence[]', SIDES, {
    '0 0 -1': 'minecraft:birch_fence', '1 0 0': 'minecraft:stone', '0 0 1': 'minecraft:oak_fence_gate[facing=east]', '-1 0 0': 'minecraft:nether_brick_fence',
  }, 'east=true,north=true,south=true,west=false'],
  ['a gate across a fence is not in line', 'oak_fence[]', SIDES, { '0 0 1': 'minecraft:oak_fence_gate[facing=north]' }, 'east=false,north=false,south=false,west=false'],
  ['pane to pane, bars, wall and glass; not to a fence', 'glass_pane[]', SIDES, {
    '0 0 -1': 'minecraft:iron_bars', '1 0 0': 'minecraft:cobblestone_wall', '0 0 1': 'minecraft:glass', '-1 0 0': 'minecraft:oak_fence',
  }, 'east=true,north=true,south=true,west=false'],
  ['a wall running straight has no post', 'cobblestone_wall[]', [...SIDES, 'up'], {
    '1 0 0': 'minecraft:cobblestone_wall', '-1 0 0': 'minecraft:cobblestone_wall',
  }, 'east=low,north=none,south=none,up=false,west=low'],
  ['a wall under stone is tall, and has a post at its end', 'cobblestone_wall[]', [...SIDES, 'up'], {
    '1 0 0': 'minecraft:cobblestone_wall', '0 1 0': 'minecraft:stone',
  }, 'east=tall,north=none,south=none,up=true,west=none'],
  ['a gate between walls is lower', 'oak_fence_gate[facing=north]', ['in_wall'], { '1 0 0': 'minecraft:cobblestone_wall' }, 'facing=north,in_wall=true'],
  ['stairs make an outer corner with those behind', 'oak_stairs[facing=north,half=bottom]', ['shape'], {
    '0 0 -1': 'minecraft:oak_stairs[facing=west,half=bottom,shape=straight]',
  }, 'facing=north,half=bottom,shape=outer_left'],
  ['and an inner one with those in front', 'oak_stairs[facing=north,half=bottom]', ['shape'], {
    '0 0 1': 'minecraft:oak_stairs[facing=east,half=bottom,shape=straight]',
  }, 'facing=north,half=bottom,shape=inner_right'],
  ['but not with upside-down ones', 'oak_stairs[facing=north,half=bottom]', ['shape'], {
    '0 0 1': 'minecraft:oak_stairs[facing=east,half=top,shape=straight]',
  }, 'facing=north,half=bottom,shape=straight'],
]

for (const [what, block, derived, around, expected] of JOINS) {
  test(`joining: ${what}`, () => {
    const { id, props } = parseState(`minecraft:${block.replace('[]', '')}`)
    assert.equal(joined(formatState(id, props), derived, [0, 0, 0], world(around)), `${id}[${expected}]`)
  })
}

test('what the neighbours decide is left out of what we send', () => {
  const stairs = 'minecraft:oak_stairs[facing=east,half=bottom,shape=straight,waterlogged=false]'
  assert.equal(valueOf(stairs, ['shape']), '~minecraft:oak_stairs[facing=east,half=bottom,waterlogged=false]')
  assert.equal(valueOf('minecraft:stone', []), 'minecraft:stone')
  assert.equal(opposite('west'), 'east')
})
