import { expect, test } from 'vitest'
import { parseNumber, showNumber, stepped, within } from './numbers'

const free = { min: null, max: null, step: null, whole: false }

test('reads what people write', () => {
  expect(parseNumber('0.85')).toBe(0.85)
  expect(parseNumber(' 0,85 ')).toBe(0.85)
  expect(parseNumber('−3')).toBe(-3)
  expect(parseNumber('1e-3')).toBe(0.001)
  expect(parseNumber('.5')).toBe(0.5)
  expect(parseNumber('')).toBeNull()
  for (const text of ['a', '1.2.3', '1,234.5', '1 2', '-', 'Infinity', '0x10'])
    expect(parseNumber(text)).toBeUndefined()
})

test('shows no digits that nobody typed', () => {
  expect(showNumber(0.1 + 0.2)).toBe('0.3')
  expect(showNumber(1e-7)).toBe('1e-7')
  expect(showNumber(12)).toBe('12')
})

test('stays inside the limits', () => {
  expect(within(5, { ...free, max: 3 })).toBe(3)
  expect(within(-5, { ...free, min: 0 })).toBe(0)
  expect(within(2.6, { ...free, whole: true })).toBe(3)
})

test('steps fit the size of the number', () => {
  expect(stepped(0.85, true, 1, { ...free, step: 0.05 })).toBe(0.9)
  expect(stepped(200, true, 1, free)).toBe(210)
  expect(stepped(0.03, false, 1, free)).toBe(0.029)
  expect(stepped(0, true, 1, free)).toBe(0.1)
  expect(stepped(3, true, 10, { ...free, whole: true, max: 9 })).toBe(9)
})
