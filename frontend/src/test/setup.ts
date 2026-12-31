// jsdom has no layout. React Flow only needs these two to exist.
class NoResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

// Node has storage of its own from version 25 on. All versions get the same one here, and every file begins with an empty one.
class Memory implements Storage {
  [name: string]: unknown
  readonly #kept = new Map<string, string>()
  get length() {
    return this.#kept.size
  }
  key = (index: number) => [...this.#kept.keys()][index] ?? null
  getItem = (name: string) => this.#kept.get(name) ?? null
  setItem = (name: string, value: string) => void this.#kept.set(name, String(value))
  removeItem = (name: string) => void this.#kept.delete(name)
  clear = () => this.#kept.clear()
}
for (const name of ['localStorage', 'sessionStorage']) {
  Object.defineProperty(globalThis, name, { value: new Memory(), configurable: true })
}

if (typeof window !== 'undefined') {
  window.ResizeObserver ??= NoResizeObserver as unknown as typeof ResizeObserver
  window.matchMedia ??= (query: string) =>
    ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList
}
