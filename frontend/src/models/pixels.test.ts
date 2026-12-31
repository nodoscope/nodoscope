import { describe, expect, test } from 'vitest'
import type { SeenPixels } from '../api/contracts.gen'
import { OTHER, type Paint } from '../viewer/colours'
import { areasOf, painted, unpacked } from './pixels'

const NO_DATA = 65535
const COLOURS: Paint[] = [
  [240, 228, 66],
  [86, 180, 233],
]

/** As the server sends it. */
function sent(width: number, kinds: number[], scores: number[] = kinds.map(() => 1)): SeenPixels {
  const packed = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes))
  const numbers = new Uint8Array(new Uint16Array(kinds).buffer)
  const height = kinds.length / width
  const shares = Uint8Array.from(scores, (score) => Math.round(255 * score))
  return { width, height, kinds: packed(numbers), scores: packed(shares) }
}

test('numbers arrive as they were sent', () => {
  const kinds = [0, 1, 255, 256, 700, NO_DATA]
  const { width, height, ...found } = unpacked(sent(3, kinds, [0, 0.2, 0.4, 0.6, 0.8, 1]))
  expect([width, height]).toEqual([3, 2])
  expect([...found.kinds]).toEqual(kinds)
  expect([...found.scores]).toEqual([0, 51, 102, 153, 204, 255])
})

describe('what counts of an answer', () => {
  const answer = unpacked(sent(5, [0, 1, 1, 2, 2, 2, 2, 3, NO_DATA, NO_DATA], [1, 1, 0.4, 0.9, 0.5, 0.5, 0.3, 1, 0, 0]))
  const shares = (classes: string[], score = 0) => {
    const { areas, rest, low } = areasOf(answer, { classes, score }, COLOURS)
    return [areas.map(({ name, share }) => [name, share]), rest, low]
  }

  test('the largest class comes first, and pixels without data don’t count at all', () => {
    expect(shares(['', 'crop', 'weed', 'stone'])).toEqual([
      [
        ['weed', 0.5],
        ['crop', 0.25],
        ['stone', 0.125],
      ],
      0.125,
      0,
    ])
  })

  test('a class without a name is nothing, and so is one of which the card knows nothing', () => {
    expect(shares(['soil', '', 'weed'])).toEqual([
      [
        ['weed', 0.5],
        ['soil', 0.125],
      ],
      0.375,
      0,
    ])
  })

  test('what has a lower score is nothing, and one that is just as high counts', () => {
    expect(shares(['', 'crop', 'weed', 'stone'], 0.5)).toEqual([
      [
        ['weed', 0.375],
        ['crop', 0.125],
        ['stone', 0.125],
      ],
      0.375,
      0.25,
    ])
    // 0.4 has become 102 of 255.
    expect(areasOf(unpacked(sent(1, [0], [0.4])), { classes: ['leaf'], score: 0.4 }, COLOURS).areas).toHaveLength(1)
  })

  test('each class has the colour of its place among those with a name', () => {
    const paints = (classes: string[]) =>
      Object.fromEntries(areasOf(answer, { classes }, COLOURS).areas.map(({ name, paint }) => [name, paint]))
    expect(paints(['', 'crop', 'weed', 'stone'])).toEqual({ crop: COLOURS[0], weed: COLOURS[1], stone: OTHER })
    expect(paints(['', '', 'weed', 'stone'])).toEqual({ weed: COLOURS[0], stone: COLOURS[1] })
  })

  test('an image without any data', () => {
    expect(areasOf(unpacked(sent(2, [NO_DATA, NO_DATA])), { classes: ['a'] }, COLOURS)).toMatchObject({
      areas: [],
      rest: 0,
      low: 0,
    })
  })
})

test('the inside of an area lets the image through, and its edge doesn’t', () => {
  // Two columns of nothing, and three of a class. The last column is an edge of the picture, not of the area.
  const places = new Int16Array([-1, -1, 0, 0, 0, -1, -1, 0, 0, 0, -1, -1, 1, 1, 1])
  const pixels = painted(places, 5, COLOURS)
  const cover = (row: number) => [0, 1, 2, 3, 4].map((column) => pixels[4 * (5 * row + column) + 3])
  expect([0, 1, 2].map(cover)).toEqual([
    [0, 0, 255, 100, 100],
    [0, 0, 255, 255, 255], // another class is below
    [0, 0, 255, 255, 255],
  ])
  expect([...pixels.slice(8, 11)]).toEqual([...(COLOURS[0] ?? [])])
  expect([...pixels.slice(4 * 14, 4 * 14 + 3)]).toEqual([...(COLOURS[1] ?? [])])
})
