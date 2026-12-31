import type { TextKey } from '../i18n'

// Every shortcut is in this list. The help window, the menus and the tooltips read it too. Where ComfyUI has a shortcut
// for the same thing, it is the same one.

export type Shortcut = {
  id: string
  /** The first one is shown. Mod: Ctrl, or Command on a Mac */
  keys: string[]
  text: TextKey
  group: 'run' | 'edit' | 'nodes' | 'view'
  /** Works also while the user types in a field */
  always?: boolean
  /** Only listed here: the browser or the canvas does it */
  elsewhere?: boolean
}

export const SHORTCUTS = [
  { id: 'run', keys: ['Mod+Enter'], text: 'run', group: 'run', always: true },
  { id: 'try', keys: ['Mod+Shift+Enter'], text: 'run.item', group: 'run', always: true },
  { id: 'stop', keys: ['Mod+Alt+Enter'], text: 'run.stop', group: 'run', always: true },
  { id: 'save', keys: ['Mod+S'], text: 'file.save', group: 'edit', always: true },
  { id: 'saveAs', keys: ['Mod+Shift+S'], text: 'file.saveAs', group: 'edit', always: true },
  { id: 'open', keys: ['Mod+O'], text: 'file.open', group: 'edit', always: true },
  { id: 'undo', keys: ['Mod+Z'], text: 'undo', group: 'edit' },
  { id: 'redo', keys: ['Mod+Y', 'Mod+Shift+Z'], text: 'redo', group: 'edit' },
  { id: 'copy', keys: ['Mod+C'], text: 'copy', group: 'edit', elsewhere: true },
  { id: 'cut', keys: ['Mod+X'], text: 'cut', group: 'edit', elsewhere: true },
  { id: 'paste', keys: ['Mod+V'], text: 'paste', group: 'edit', elsewhere: true },
  { id: 'pasteWired', keys: ['Mod+Shift+V'], text: 'paste.wired', group: 'edit', elsewhere: true },
  { id: 'duplicate', keys: ['Mod+D'], text: 'duplicate', group: 'edit' },
  { id: 'all', keys: ['Mod+A'], text: 'select.all', group: 'edit' },
  { id: 'remove', keys: ['Delete', 'Backspace'], text: 'remove', group: 'edit' },
  { id: 'add', keys: ['/'], text: 'node.add', group: 'nodes' },
  { id: 'travel', keys: ['←', '↑', '→', '↓'], text: 'keys.travel', group: 'nodes', elsewhere: true },
  { id: 'select', keys: ['Enter', 'Esc'], text: 'keys.select', group: 'nodes', elsewhere: true },
  { id: 'several', keys: ['Shift+Enter'], text: 'keys.several', group: 'nodes', elsewhere: true },
  { id: 'more', keys: ['Shift+F10'], text: 'node.more', group: 'nodes', elsewhere: true },
  { id: 'about', keys: ['I'], text: 'about', group: 'nodes' },
  { id: 'rename', keys: ['F2'], text: 'rename', group: 'nodes' },
  { id: 'mute', keys: ['Mod+M'], text: 'mute', group: 'nodes' },
  { id: 'bypass', keys: ['Mod+B'], text: 'bypass', group: 'nodes' },
  { id: 'collapse', keys: ['Alt+C'], text: 'collapse', group: 'nodes' },
  { id: 'frame', keys: ['Mod+G'], text: 'frame.around', group: 'nodes' },
  { id: 'fit', keys: ['.'], text: 'fit', group: 'view' },
  { id: 'zoomIn', keys: ['Alt+='], text: 'zoom.in', group: 'view' },
  { id: 'zoomOut', keys: ['Alt+-'], text: 'zoom.out', group: 'view' },
  { id: 'nodes', keys: ['N'], text: 'panel.nodes', group: 'view' },
  { id: 'guide', keys: ['G'], text: 'panel.guide', group: 'view' },
  { id: 'runs', keys: ['Q'], text: 'panel.runs', group: 'view' },
  { id: 'viewer', keys: ['V'], text: 'panel.viewer', group: 'view' },
  { id: 'overlay', keys: ['H'], text: 'viewer.overlay', group: 'view' },
  { id: 'measure', keys: ['M'], text: 'viewer.measure', group: 'view' },
  { id: 'minimap', keys: ['Alt+M'], text: 'minimap', group: 'view' },
  { id: 'before', keys: ['['], text: 'item.before', group: 'view' },
  { id: 'next', keys: [']'], text: 'item.next', group: 'view' },
  { id: 'nextPart', keys: ['F6'], text: 'keys.next', group: 'view', always: true },
  { id: 'partBefore', keys: ['Shift+F6'], text: 'keys.before', group: 'view', always: true },
  { id: 'help', keys: ['F1', '?'], text: 'help', group: 'view', always: true },
] as const satisfies Shortcut[]

export type ShortcutId = (typeof SHORTCUTS)[number]['id']

export const MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

/** For people: "Ctrl+Z", or "⌘Z" on a Mac. */
export function shownKeys(keys: string): string {
  if (!MAC) return keys.replace('Mod', 'Ctrl')
  const signs = { Mod: '⌘', Shift: '⇧', Alt: '⌥', Enter: '↩', Delete: '⌦', Backspace: '⌫' }
  return keys
    .split('+')
    .map((key) => signs[key as keyof typeof signs] ?? key)
    .join('')
}

export const keysOf = (id: ShortcutId): string =>
  shownKeys(SHORTCUTS.find((shortcut) => shortcut.id === id)?.keys[0] ?? '')

export const isSingle = (keys: string): boolean => keys.length === 1

type Press = Pick<KeyboardEvent, 'key' | 'code' | 'ctrlKey' | 'metaKey' | 'shiftKey' | 'altKey'>

/**
 * Letters are compared by what is printed on the key, and by its place as well: with a Greek or Russian keyboard, Ctrl+Z
 * is still the key at the place of Z. On a Mac, Alt changes the letter.
 */
export function matches(press: Press, keys: string): boolean {
  const parts = keys.split('+')
  const key = parts.pop() ?? ''
  const sign = key.length === 1 && !/[a-z]/i.test(key)
  if ((press.ctrlKey || press.metaKey) !== parts.includes('Mod')) return false
  if (press.altKey !== parts.includes('Alt')) return false
  // A sign such as "?" needs Shift on some keyboards and not on others.
  if (!sign && press.shiftKey !== parts.includes('Shift')) return false
  if (press.key.toLowerCase() === key.toLowerCase()) return true
  if (/^[a-z]$/i.test(key)) return !/^[a-z]$/i.test(press.key) && press.code === `Key${key.toUpperCase()}`
  if (key === '=') return press.key === '+' || press.code === 'Equal' || press.code === 'NumpadAdd'
  if (key === '-') return press.code === 'Minus' || press.code === 'NumpadSubtract'
  return false
}

/** `single`: those that are only a letter or a sign, such as N, count too, unless the user types a text */
export const findShortcut = (press: Press, { typing = false, single = true } = {}): ShortcutId | undefined =>
  SHORTCUTS.filter((each) => !('elsewhere' in each) && (!typing || 'always' in each)).find((each) =>
    each.keys.some((keys) => ((single && !typing) || !isSingle(keys)) && matches(press, keys)),
  )?.id
