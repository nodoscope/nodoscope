import { expect, test } from 'vitest'
import { left, seconds, size } from './time'

test('times', () => {
  expect(seconds(0)).toBe('0 s')
  expect(seconds(0.042)).toBe('0.04 s')
  expect(seconds(0.0951)).toBe('0.1 s')
  expect(seconds(0.62)).toBe('0.6 s')
  expect(seconds(40.4)).toBe('40 s')
  expect(seconds(59.7)).toBe('1 min 0 s')
  expect(seconds(185)).toBe('3 min 5 s')
  expect(seconds(7440)).toBe('2 h 4 min')
})

test('remaining times', () => {
  expect([59, 61, 482, 3560].map(left)).toEqual([
    'less than a minute left',
    'about 1 min left',
    'about 8 min left',
    'about 59 min left',
  ])
  expect([3599, 13_500, 35_900].map(left)).toEqual(['about 1 h left', 'about 3 h 45 min left', 'about 10 h left'])
})

test('sizes', () => {
  expect(size(12)).toBe('12 B')
  expect(size(80_687_375)).toBe('80.7 MB')
  expect(size(1_250_000_000)).toBe('1.3 GB')
  expect(size(999_900)).toBe('1.0 MB')
})
