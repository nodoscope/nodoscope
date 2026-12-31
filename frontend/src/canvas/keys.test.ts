import { expect, test } from 'vitest'
import { findShortcut, matches, SHORTCUTS } from './keys'

const press = (key: string, more: Partial<KeyboardEvent> = {}) => ({
  key,
  code: /^[a-z]$/i.test(key) ? `Key${key.toUpperCase()}` : key,
  ctrlKey: false,
  metaKey: false,
  shiftKey: false,
  altKey: false,
  ...more,
})

test('finds shortcuts on Windows, Linux and a Mac', () => {
  expect(findShortcut(press('Enter', { ctrlKey: true }))).toBe('run')
  expect(findShortcut(press('Enter', { metaKey: true }))).toBe('run')
  expect(findShortcut(press('Enter', { ctrlKey: true, shiftKey: true }))).toBe('try')
  expect(findShortcut(press('Z', { ctrlKey: true, shiftKey: true }))).toBe('redo')
  expect(findShortcut(press('ç', { code: 'KeyC', altKey: true }))).toBe('collapse')
  expect(findShortcut(press('Backspace'))).toBe('remove')
})

test('works with other alphabets and other keyboards', () => {
  expect(findShortcut(press('я', { code: 'KeyZ', ctrlKey: true }))).toBe('undo')
  // On a German keyboard, Z and Y have changed places. What is printed on the key counts.
  expect(findShortcut(press('z', { code: 'KeyY', ctrlKey: true }))).toBe('undo')
  expect(findShortcut(press('?', { code: 'Minus', shiftKey: true }))).toBe('help')
  expect(findShortcut(press('/', { code: 'Digit7', shiftKey: true }))).toBe('add')
})

test('leaves other keys alone', () => {
  expect(findShortcut(press('z'))).toBeUndefined()
  expect(findShortcut(press('Enter'))).toBeUndefined()
  expect(findShortcut(press('n', { ctrlKey: true }))).toBeUndefined()
  expect(findShortcut(press('c', { ctrlKey: true }))).toBeUndefined() // the browser sends a copy event
})

test('while somebody types a text, a letter or a sign belongs to the text', () => {
  const found = (key: string, more?: Partial<KeyboardEvent>) => findShortcut(press(key, more), { typing: true })
  expect(['?', 'n', 'z', 'Delete'].map((key) => found(key))).toEqual(Array(4).fill(undefined))
  expect([found('F1'), found('F6'), found('s', { ctrlKey: true })]).toEqual(['help', 'nextPart', 'save'])
})

test('letters and signs alone can be switched off, for people who dictate or press keys by mistake', () => {
  const found = (key: string, more?: Partial<KeyboardEvent>) => findShortcut(press(key, more), { single: false })
  expect(['n', '/', '?', '.', '['].map((key) => found(key))).toEqual(Array(5).fill(undefined))
  expect(found('z', { ctrlKey: true })).toBe('undo')
  expect([found('Delete'), found('F2'), found('F6'), found('F1')]).toEqual(['remove', 'rename', 'nextPart', 'help'])
})

test('no shortcut is taken twice', () => {
  const all = SHORTCUTS.flatMap((shortcut) => shortcut.keys)
  expect(new Set(all).size).toBe(all.length)
  expect(matches(press('.'), '.')).toBe(true)
})
