/** The design as the placement rules see it: names, firm sides and full blocks at a cell. */

import type { Doc } from '../doc.ts'
import { CUBE } from '../palette.ts'
import { idOfState } from '../states.ts'
import type { Vec3 } from '../world.ts'
import { type Direction, DIRECTIONS } from './directions.ts'
import { joined } from './joins.ts'
import type { Placed, Surroundings } from './placement.ts'

export class Site implements Surroundings {
  readonly #doc: Doc
  readonly #derivedOf: (id: string) => readonly string[]

  constructor(doc: Doc, derivedOf: (id: string) => readonly string[]) {
    this.#doc = doc
    this.#derivedOf = derivedOf
  }

  at = (cell: Vec3): string => this.#doc.nameAt(...cell)

  firm(cell: Vec3, side: Direction): boolean {
    const id = this.#doc.idAt(cell)
    const { kind, solid } = this.#doc.palette
    // Glass hides nothing and yet is firm; leaves look full and yet aren't.
    if (kind[id] === CUBE) return !this.at(cell).includes('leaves')
    return ((solid[id] >> DIRECTIONS.indexOf(side)) & 1) === 1
  }

  isFullBlock(cell: Vec3): boolean {
    return this.#doc.palette.kind[this.#doc.idAt(cell)] === CUBE
  }

  /** These blocks joined to their neighbours and to each other, before they are part of the design. */
  joined(placed: Placed[]): Placed[] {
    const now = new Map(placed.map(({ cell, state }) => [String(cell), state]))
    const around: Surroundings = {
      at: (cell) => now.get(String(cell)) ?? this.at(cell),
      firm: (cell, side) => !now.has(String(cell)) && this.firm(cell, side),
      isFullBlock: (cell) => this.isFullBlock(cell),
    }
    return placed.map(({ cell, state }) => ({ cell, state: joined(state, this.#derivedOf(idOfState(state)), cell, around) }))
  }
}
