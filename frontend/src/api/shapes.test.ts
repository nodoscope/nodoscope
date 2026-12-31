import { expect, test } from 'vitest'
import { decode } from './shapes'

test('outlines are read as the server writes them', () => {
  // Two rings: a triangle of row 3 and a line of row 7.
  const head = JSON.stringify({ rings: 2, points: 5, more: true })
  const length = Math.ceil((head.length + 1) / 4) * 4
  const buffer = new ArrayBuffer(length + 4 * (2 + 3 + 10))
  new Uint8Array(buffer).set(new TextEncoder().encode(`${head.padEnd(length - 1)}\n`))
  new Uint32Array(buffer, length, 5).set([3, 7, 0, 3, 5])
  new Float32Array(buffer, length + 20, 10).set([0, 0, 1.5, 0, 0, 1, 5, 5, 6, 6])
  const outlines = decode(buffer)
  expect([...outlines.rows]).toEqual([3, 7])
  expect([...outlines.starts]).toEqual([0, 3, 5])
  expect([...outlines.points.subarray(6)]).toEqual([5, 5, 6, 6])
  expect(outlines.more).toBe(true)
})
