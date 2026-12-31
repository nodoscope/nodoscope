import { expect, test } from 'vitest'
import { hidesPorts, nameSize } from './names'

test('names can be read from far away, and still fit into their nodes', () => {
  expect([1, 0.8, 0.66].map(nameSize)).toEqual([null, null, null])
  for (const zoom of [0.65, 0.58, 0.5, 0.34, 0.28]) {
    const onScreen = (nameSize(zoom) ?? 0) * zoom
    expect(Math.abs(onScreen - 11)).toBeLessThan(0.5)
  }
  expect(nameSize(0.1)).toBe(nameSize(0.2))
  expect([1, 0.58, 0.34].map(hidesPorts)).toEqual([false, false, true])
})
