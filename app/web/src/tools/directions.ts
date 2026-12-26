/** The six directions by name, in the order of the faces, and which of them we look in. */

import { FACE_NORMALS } from '../palette.ts'
import type { Vec3 } from '../world.ts'

export type Compass = 'north' | 'east' | 'south' | 'west'
export type Direction = 'down' | 'up' | Compass

export const DIRECTIONS: Direction[] = ['down', 'up', 'north', 'south', 'west', 'east']
/** Clockwise seen from above. */
export const COMPASS: Compass[] = ['north', 'east', 'south', 'west']

export const turned = (facing: Compass, quarters: number): Compass => COMPASS[(COMPASS.indexOf(facing) + quarters) & 3]
export const opposite = <D extends Direction>(facing: D): D => DIRECTIONS[DIRECTIONS.indexOf(facing) ^ 1] as D

export function step(cell: Vec3, direction: Direction): Vec3 {
  const [x, y, z] = FACE_NORMALS[DIRECTIONS.indexOf(direction)]
  return [cell[0] + x, cell[1] + y, cell[2] + z]
}

/** The compass direction we look in. */
export const heading = (yaw: number): Compass => COMPASS[Math.round(yaw / (Math.PI / 2)) & 3]

/** All six directions, the one we look in most first and the one behind us last. */
export function lookingOrder(yaw: number, pitch: number): Direction[] {
  const flat = Math.cos(pitch)
  const along: [Direction, number][] = [
    ['up', Math.sin(pitch)],
    ['east', Math.sin(yaw) * flat],
    ['south', -Math.cos(yaw) * flat],
  ]
  const ahead = along
    .toSorted((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
    .map(([direction, share]) => (share > 0 ? direction : opposite(direction)))
  return [...ahead, ...ahead.toReversed().map(opposite)]
}
