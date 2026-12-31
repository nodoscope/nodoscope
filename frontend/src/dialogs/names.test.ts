import { expect, test } from 'vitest'
import { fits, free, inside, wholeFolder } from './names'

test('a path is written as on this computer', () => {
  expect(inside('C:\\', 'count')).toBe('C:\\count')
  expect(inside('C:\\My images', 'count')).toBe('C:\\My images\\count')
  expect(inside('/', 'count')).toBe('/count')
  expect(inside('/home/ann', 'count')).toBe('/home/ann/count')
})

test('a new folder never has the name of another one', () => {
  expect(free('Count-results', new Set())).toBe('Count-results')
  expect(free('Count-results', new Set(['count-results', 'count-results-2']))).toBe('Count-results-3')
})

test('files are found by a part of their name', () => {
  expect(['A1_w1.tif', 'A1_W2.tif', 'w1.txt'].filter((name) => fits(name, '_w1'))).toEqual(['A1_w1.tif'])
  expect(['A1_s1_w1.tif', 'A1_w1_s1.tif'].filter((name) => fits(name, 's1*w1'))).toEqual(['A1_s1_w1.tif'])
  expect(fits('anything', '')).toBe(true)
})

test('a whole folder is written so that new files in it take part', () => {
  expect(wholeFolder({ path: 'C:\\plots', sample: null }, '')).toBe('C:\\plots')
  expect(wholeFolder({ path: 'C:\\plot [3]', sample: null }, '_w1')).toBe('C:\\plot [[]3]\\*_w1*')
  expect(wholeFolder({ path: '/plots', sample: null }, '_w1')).toBe('/plots/*_w1*')
  expect(wholeFolder({ path: 'C:\\samples\\nuclei', sample: 'sample:nuclei' }, 'w1')).toBe('sample:nuclei/*w1*')
})
