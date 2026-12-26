/** Numbers and times as James reads them. */

const numbers = new Intl.NumberFormat('en-US')
export const count = (n: number): string => numbers.format(n)
export const plural = (n: number, one: string, many = `${one}s`): string => `${count(n)} ${n === 1 ? one : many}`

/** One or several things as part of a sentence: `a, b and c`. */
export const listed = (things: string[]): string =>
  things.length < 2 ? things.join() : `${things.slice(0, -1).join(', ')} and ${things.at(-1)}`

const KINDS: Record<string, string> = { parts: 'the part', palettes: 'the palette', generators: 'the generator' }

/** What an undo had to leave as it is; empty when it left nothing. Entries come as `parts tower`. */
export function leftAlone(blocks = 0, entries: string[] = []): string {
  const others = entries.map((entry) => {
    const [kind, name] = entry.split(' ')
    return KINDS[kind] ? `${KINDS[kind]} “${name}”` : `the ${kind === 'settings' ? `setting “${name}”` : entry}`
  })
  const left = [...(blocks > 0 ? [plural(blocks, 'block')] : []), ...others]
  return left.length > 0 ? `Changed since then, so left as it is: ${listed(left)}.` : ''
}

export function ago(seconds: number): string {
  const passed = Date.now() / 1000 - seconds
  if (passed < 60) return 'just now'
  if (passed < 3600) return `${Math.floor(passed / 60)} min ago`
  if (passed < 86400) return `${Math.floor(passed / 3600)} h ago`
  return dateOf(new Date(seconds * 1000))
}

function dateOf(date: Date): string {
  const month = date.toLocaleString('en-US', { month: 'short' })
  return `${date.getDate()}/${month}(${date.getMonth() + 1})/${date.getFullYear()}`
}

export function exactly(seconds: number): string {
  const date = new Date(seconds * 1000)
  return `${dateOf(date)}, ${date.getHours()}:${String(date.getMinutes()).padStart(2, '0')}`
}
