/** A value that tells its listeners when it changes. */
export class Signal<T> {
  #value: T
  readonly #listeners = new Set<(value: T) => void>()

  constructor(value: T) {
    this.#value = value
  }

  get value(): T {
    return this.#value
  }

  set value(value: T) {
    if (Object.is(value, this.#value)) return
    this.#value = value
    for (const listener of this.#listeners) listener(value)
  }

  /** Calls back now and on every change. */
  on(listener: (value: T) => void): void {
    this.#listeners.add(listener)
    listener(this.#value)
  }
}
