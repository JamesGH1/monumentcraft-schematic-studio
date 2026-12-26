/** Block states as text: `minecraft:oak_stairs[facing=north,half=bottom]`. */

export type Props = Record<string, string>

export interface State {
  id: string
  props: Props
}

export function parseState(text: string): State {
  const [id, list] = text.split('[')
  const props = list ? Object.fromEntries(list.slice(0, -1).split(',').map((pair) => pair.split('='))) : {}
  return { id, props }
}

export function formatState(id: string, props: Props): string {
  const pairs = Object.keys(props)
    .sort()
    .map((name) => `${name}=${props[name]}`)
  return pairs.length ? `${id}[${pairs.join(',')}]` : id
}

export const idOfState = (text: string): string => text.split('[')[0]

/** What to send for a state: without the properties its neighbours decide, as an `~auto` value. */
export function valueOf(state: string, derived: readonly string[]): string {
  if (derived.length === 0) return state
  const { id, props } = parseState(state)
  const kept = Object.fromEntries(Object.entries(props).filter(([name]) => !derived.includes(name)))
  return `~${formatState(id, kept)}`
}

/** `minecraft:oak_stairs` → `Oak Stairs`, for blocks the game gives no name. */
export function readableId(id: string): string {
  const words = id.replace(/^.*:/, '').split('_')
  return words.map((word) => word[0]?.toUpperCase() + word.slice(1)).join(' ')
}
