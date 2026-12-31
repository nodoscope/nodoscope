import { describe, expect, test } from 'vitest'
import type { PixelSize } from '../api/contracts.gen'
import type { Outlines } from '../api/shapes'
import { coloursOf, onRamp, usualColumn } from './colours'
import { lineFor, markLayers, rulerLayers } from './layers'
import { namesIn, onEdge, regionsOf } from './names'
import {
  areaText,
  between,
  boxAround,
  earthText,
  fitted,
  kept,
  lengthOf,
  limits,
  onEarth,
  scaleBar,
  scaleOf,
  toFrame,
  toImage,
  viewOf,
  viewOfPart,
  zoomed,
} from './place'
import { boxesOf, densityOf, fromCorners, nearest, objectAt, only, polygonsOf, rowsAt, usualSize } from './shapes'

type Ring = [row: number, points: [number, number][]]

function outlines(...rings: Ring[]): Outlines {
  const starts = [0]
  for (const [, points] of rings) starts.push((starts.at(-1) ?? 0) + points.length)
  return {
    rows: Uint32Array.from(rings, ([row]) => row),
    starts: Uint32Array.from(starts),
    points: Float32Array.from(rings.flatMap(([, points]) => points.flat())),
    more: false,
  }
}

const square = (left: number, top: number, size: number): [number, number][] => [
  [left, top],
  [left + size, top],
  [left + size, top + size],
  [left, top + size],
  [left, top],
]

describe('which object is at a point', () => {
  const found = outlines(
    [0, square(0, 0, 100)],
    [0, square(40, 40, 20)], // a hole
    [1, square(10, 10, 20)], // inside of object 0
    [3, square(200, 0, 10)], // in two pieces
    [3, square(220, 0, 10)],
    [4, square(45, 45, 5)], // in the hole
  )
  const at = (x: number, y: number, skip?: (row: number) => boolean) => objectAt(found, boxesOf(found), x, y, skip)

  test('its outline, and not the box around it', () => {
    expect(at(80, 80)).toBe(0)
    expect(at(150, 50)).toBe(-1)
    const triangle = outlines([
      7,
      [
        [0, 0],
        [10, 0],
        [0, 10],
        [0, 0],
      ],
    ])
    expect(objectAt(triangle, boxesOf(triangle), 2, 2)).toBe(7)
    expect(objectAt(triangle, boxesOf(triangle), 9, 9)).toBe(-1)
  })

  test('holes, pieces and objects on top of each other', () => {
    expect(at(55, 55)).toBe(-1)
    expect(at(47, 47)).toBe(4)
    expect(at(15, 15)).toBe(1)
    expect([at(205, 5), at(215, 5), at(225, 5)]).toEqual([3, -1, 3])
  })

  test('what is hidden can be clicked through', () => {
    expect(at(15, 15, (row) => row === 1)).toBe(0)
    expect(at(80, 80, () => true)).toBe(-1)
  })

  test('pieces with their holes', () => {
    const pieces = polygonsOf(found).map(({ row, rings }) => [row, rings.length])
    expect(pieces).toEqual([
      [0, 2],
      [1, 1],
      [3, 1],
      [3, 1],
      [4, 1],
    ])
    expect(polygonsOf(found)[0]?.rings[1]).toEqual(square(40, 40, 20))
  })

  test('the size of most of them decides how thick the lines are', () => {
    expect(usualSize(boxesOf(found))).toBe(20)
    expect(usualSize(new Float32Array(0))).toBe(0)
    expect([1, 10, 13, 100].map(lineFor)).toEqual([0.7, 1, 1.4, 1.8])
  })

  test('the nearest point within reach', () => {
    const points = Float32Array.from([0, 0, 10, 0, Number.NaN, Number.NaN, 13, 0])
    expect(nearest(points, 11, 0, 5)).toBe(1)
    expect(nearest(points, 11, 0, 5, (row) => row === 1)).toBe(3)
    expect(nearest(points, 50, 50, 5)).toBe(-1)
  })

  test('the outlines of one object alone', () => {
    const { rows, starts, points } = only(found, (row) => row === 3)
    expect([[...rows], [...starts], points.length]).toEqual([[3, 3], [0, 5, 10], 20])
    expect([...points.subarray(0, 2), ...points.subarray(10, 12)]).toEqual([200, 0, 220, 0])
    expect(only(found, () => false)).toMatchObject({ rows: new Uint32Array(0), starts: new Uint32Array(1) })
  })

  test('counts in squares that end where the image ends', () => {
    const points = Float32Array.from([1, 1, 2, 2, 15, 1, 24, 20, Number.NaN, Number.NaN])
    const { columns, rows, counts, most } = densityOf(points, { width: 24, height: 20 }, 10)
    expect([columns, rows, [...counts], most]).toEqual([2, 2, [2, 1, 0, 1], 2])
    expect(densityOf(points, { width: 24, height: 3 }, 10).rows).toBe(1)
  })
})

describe('regions that hold a point', () => {
  const ring = (left: number, top: number, size: number) => square(left, top, size)
  const plots = outlines(
    [0, ring(0, 0, 10)],
    [1, ring(10, 0, 10)], // beside it
    [2, ring(5, 0, 10)], // half on each of them
    [3, ring(40, 0, 20)],
    [3, ring(45, 5, 10)], // a hole
  )
  const at = (x: number, y: number) => rowsAt(plots, boxesOf(plots), x, y)

  test('are all of them, and on a border the first one', () => {
    expect(at(2, 2)).toEqual([0])
    expect(at(7, 2)).toEqual([0, 2])
    expect(at(10, 2)).toEqual([2])
    expect(at(20, 2)).toEqual([1])
    expect(at(0, 0)).toEqual([0])
    expect(at(30, 2)).toEqual([])
    expect(at(42, 2)).toEqual([3])
    expect(at(50, 10)).toEqual([])
    expect(at(45, 10)).toEqual([3])
  })

  test('between two plots without another one on top', () => {
    const two = fromCorners([ring(0, 0, 10).slice(0, 4), ring(10, 0, 10).slice(0, 4)])
    expect(rowsAt(two, boxesOf(two), 10, 5)).toEqual([0])
    expect([...two.starts]).toEqual([0, 5, 10])
    expect([...two.points.slice(8, 10)]).toEqual([0, 0])
  })
})

describe('a part of the image', () => {
  const frame = { width: 400, height: 200 }
  test('fills the window', () => {
    const view = viewOfPart(1000, 500, 1100, 700, frame)
    expect([view.x, view.y]).toEqual([1050, 600])
    const [first, last] = [toFrame(view, frame, { x: 1000, y: 500 }), toFrame(view, frame, { x: 1100, y: 700 })]
    expect([first.y, last.y].map(Math.round)).toEqual([15, 185]) // its height is what fits only just
    expect(first.x).toBeGreaterThan(100)
  })

  test('is not made larger than anybody needs', () => {
    expect(viewOfPart(10, 10, 11, 11, frame).zoom).toBe(5)
  })
})

describe('names of regions', () => {
  const frame = { width: 400, height: 300 }
  const whole = { x: 200, y: 150, zoom: 0 } // one pixel of the image is one of the window
  const plots = outlines(
    [0, square(100, 100, 80)],
    [1, square(200, 100, 20)],
    [
      2,
      [
        [250, 100],
        [380, 100],
        [380, 280],
        [340, 280],
        [340, 140],
        [250, 140],
        [250, 100],
      ],
    ], // like a 7
  )
  const names = (view: typeof whole, texts = ['A1', 'B1', 'C1'], skip?: (row: number) => boolean) =>
    namesIn(plots, regionsOf(plots, boxesOf(plots)), texts, view, frame, skip)

  test('are in the middle, if there is room', () => {
    const [first, last, ...others] = names(whole)
    expect(first).toEqual({ row: 0, text: 'A1', x: 140, y: 140 })
    expect(others).toEqual([]) // the small one gets no name
    // Its middle isn't inside, so the name goes to where the region is.
    expect(last).toEqual({ row: 2, text: 'C1', x: 354, y: 190 })
    expect(names(whole, ['a name that is much longer', '', 'C1']).map(({ row }) => row)).toEqual([2])
    expect(names(whole, undefined, (row) => row === 0).map(({ row }) => row)).toEqual([2])
    expect(names({ ...whole, x: 210, y: 110, zoom: 2 }).map(({ row }) => row)).toContain(1)
  })

  test('stay in sight when the region is larger than the window', () => {
    const [name] = names({ x: 172, y: 172, zoom: 4 }) // 25 x 19 pixels around its lower right corner
    expect(name?.row).toBe(0)
    expect([name?.x, name?.y]).toEqual([14, 9]) // as close to its middle as possible
    expect(names({ x: 5, y: 5, zoom: 4 })).toEqual([])
  })

  test('can go to the upper edge, so that they hide nothing inside', () => {
    const places = regionsOf(plots, boxesOf(plots))
    const above = (view: typeof whole) => onEdge(names(view), plots, places, view, frame).map(({ x, y }) => [x, y])
    expect(above(whole)).toEqual([
      [140, 100],
      [354, 100],
    ])
    expect(above({ ...whole, x: 140, y: 280 })).toEqual([[200, 11]]) // its edge is above the window
  })
})

describe('layers', () => {
  test('one name never stands for two kinds, because deck.gl keeps what it prepared for a name', () => {
    const [spot, ring] = [{ x: 1, y: 1 }, outlines([0, square(0, 0, 10)])]
    const all = [...markLayers('chosen', null, spot), ...markLayers('chosen', ring, spot), ...rulerLayers(spot, spot)]
    const kinds = new Map(all.map((layer) => [layer.id, layer.constructor]))
    for (const layer of all) expect(layer.constructor).toBe(kinds.get(layer.id))
  })
})

describe('colours', () => {
  const paint = (colours: { paints: Uint8Array }, row: number) => [...colours.paints.subarray(3 * row, 3 * row + 3)]

  test('results have the colours of the picture that Draw objects makes', () => {
    const colours = coloursOf(['matched', 'extra', 'matched'], false)
    expect(colours.groups?.map(({ name, count }) => [name, count])).toEqual([
      ['matched', 2],
      ['missed', 0],
      ['extra', 1],
    ])
    expect(paint(colours, 0)).toEqual([86, 180, 233])
    expect(paint(colours, 1)).toEqual([213, 94, 0])
    expect([...(colours.groupOf ?? [])]).toEqual([0, 2, 0])
    expect(coloursOf(['not checked'], false).groups?.map(({ name }) => name)).toEqual(['not checked'])
  })

  test('other words in the order of the alphabet, and too many share one colour', () => {
    const words = ['b', 'a', null, ...'cdefghij']
    const colours = coloursOf(words, false)
    expect(colours.groups?.slice(0, 3).map(({ name }) => name)).toEqual(['', 'a', 'b'])
    expect(paint(colours, words.indexOf('i'))).toEqual(paint(colours, words.indexOf('j')))
    expect(paint(colours, words.indexOf('a'))).not.toEqual(paint(colours, words.indexOf('b')))
  })

  test('numbers from light to dark, and one giant changes nothing', () => {
    const values = [...Array.from({ length: 200 }, (_, n) => n), 1e9, null]
    const colours = coloursOf(values, true)
    expect(colours.range).toEqual({ low: 2, high: 198 })
    expect(paint(colours, 0)).toEqual([...onRamp(0)])
    expect(paint(colours, 200)).toEqual([...onRamp(1)])
    expect(paint(colours, 201)).toEqual([150, 150, 150]) // unknown
    expect(coloursOf([5, 5], true).range).toEqual({ low: 5, high: 5 })
    expect(coloursOf([], true).range).toEqual({ low: 0, high: 0 })
  })

  test('which column is used at first', () => {
    const column = (name: string) => ({ name, kind: 'text', unit: null, label: '' })
    expect(usualColumn([column('object'), column('class'), column('result')])).toBe('result')
    expect(usualColumn([column('object')])).toBe('')
  })
})

describe('the window and the image', () => {
  const image = { width: 1000, height: 500 }
  const frame = { width: 424, height: 324 }

  test('the whole image fits, and a tiny one stays small', () => {
    const view = fitted(image, frame)
    expect(toFrame(view, frame, { x: 0, y: 0 }).x).toBeCloseTo(12)
    expect(toFrame(view, frame, { x: 1000, y: 0 }).x).toBeCloseTo(412)
    expect(fitted({ width: 2, height: 2 }, frame).zoom).toBe(5)
    expect(Number.isFinite(fitted(image, { width: 0, height: 0 }).zoom)).toBe(true)
  })

  test('there and back', () => {
    const view = { x: 300, y: 200, zoom: 1.5 }
    const spot = toFrame(view, frame, toImage(view, frame, { x: 17, y: 211 }))
    expect(spot.x).toBeCloseTo(17)
    expect(spot.y).toBeCloseTo(211)
  })

  test('zooming keeps the point under the pointer', () => {
    const [view, at] = [
      { x: 300, y: 200, zoom: 0 },
      { x: 40, y: 60 },
    ]
    const before = toImage(view, frame, at)
    const after = toImage(zoomed(view, frame, 2, at), frame, at)
    expect(after.x).toBeCloseTo(before.x)
    expect(after.y).toBeCloseTo(before.y)
  })

  test('on the way to a goal, one point of the window stays where it is', () => {
    const [from, to] = [
      { x: 6000, y: 6000, zoom: -4 },
      { x: 1000, y: 9000, zoom: 2 },
    ]
    // That point is where both views show the same part of the image.
    const reach = 2 ** -from.zoom - 2 ** -to.zoom
    const fixed = { x: frame.width / 2 + (to.x - from.x) / reach, y: frame.height / 2 + (to.y - from.y) / reach }
    const place = toImage(from, frame, fixed)
    for (const done of [0, 0.2, 0.5, 0.9, 1]) {
      const seen = toImage(between(from, to, done), frame, fixed)
      expect(seen.x).toBeCloseTo(place.x, 5)
      expect(seen.y).toBeCloseTo(place.y, 5)
    }
    expect(between(from, to, 1)).toEqual(to)
    expect(between(from, { ...to, zoom: -4 }, 0.5)).toEqual({ x: 3500, y: 7500, zoom: -4 })
  })

  test('nobody gets lost', () => {
    const { least, most } = limits(image, frame)
    expect(kept({ x: -900, y: 9000, zoom: 99 }, image, frame)).toEqual({ x: 0, y: 500, zoom: most })
    expect(kept({ x: 10, y: 10, zoom: -99 }, image, frame).zoom).toBe(least)
  })

  test('the picture moves no more than an object needs', () => {
    const whole = fitted(image, frame)
    const large = 40 / scaleOf(whole) // on the screen it has 40 pixels
    expect(viewOf({ x: 1, y: 1 }, large, whole, image, frame)).toEqual(whole) // the whole image is in sight already

    const near = { x: 300, y: 250, zoom: 2 }
    expect(viewOf({ x: 310, y: 255 }, 20, near, image, frame)).toEqual(near)
    const middle = { x: image.width / 2, y: image.height / 2 }
    expect(viewOf(middle, 20, { ...near, x: 0, y: 0 }, image, frame)).toEqual({ ...middle, zoom: 2 })
    expect(viewOf(middle, 2, near, image, frame)).toEqual({
      ...middle,
      zoom: Math.min(limits(image, frame).most, Math.log2(45)),
    })
    expect(2 * scaleOf(viewOf(middle, 2, near, image, frame))).toBeGreaterThan(24) // it was too small to be seen

    // At a corner of the image, little of the window is wasted on what is beside it.
    const corner = toFrame(viewOf({ x: 0, y: 0 }, 20, near, image, frame), frame, { x: 0, y: 0 })
    expect(corner.x / frame.width).toBeCloseTo(0.12)
    expect(corner.y / frame.height).toBeCloseTo(0.12)
  })

  test('a small movement needs no other outlines', () => {
    const box = boxAround({ x: 5000, y: 5000, zoom: 0 }, frame)
    expect(boxAround({ x: 5010, y: 4990, zoom: 0.1 }, frame)).toEqual(box)
    expect(box[0]).toBeLessThanOrEqual(5000 - 212)
    expect(box[3]).toBeGreaterThanOrEqual(5000 + 162)
  })
})

describe('places on the ground', () => {
  const size = { width: 200, height: 100 }
  // West to east from 179° to 181°, and north to south from 10° to 8°.
  const places = [0, 1, 2].flatMap((row) => [0, 1, 2].flatMap((column) => [179 + column, 10 - row]))

  test('are between those that are known', () => {
    expect(onEarth(places, size, { x: 0, y: 0 })).toEqual({ east: 179, north: 10 })
    expect(onEarth(places, size, { x: 50, y: 75 })).toEqual({ east: 179.5, north: 8.5 })
    expect(onEarth(places, size, { x: 200, y: 100 })).toEqual({ east: -179, north: 8 }) // across the date line
    expect(onEarth(places, size, { x: 201, y: 50 })).toBeNull()
    expect(onEarth(places, size, { x: 5, y: -1 })).toBeNull()
  })

  test('as people write them', () => {
    expect(earthText({ east: -3.1234567, north: 37.5 })).toBe('37.500000° N, 3.123457° W')
    expect(earthText({ east: 9, north: -9 })).toBe('9.000000° S, 9.000000° E')
  })
})

describe('areas', () => {
  test('in a unit that is easy to read', () => {
    const pixel = (size: number, unit: PixelSize['unit']) => ({ x: size, y: size, unit })
    expect(areaText(453, null)).toBe('453 px')
    expect(areaText(1_000_000, pixel(0.02, 'm'))).toBe('400 m²')
    expect(areaText(1_000_000, pixel(0.5e-6, 'um'))).toBe('250,000 µm²')
    expect(areaText(100, pixel(0.02, 'm'))).toBe('0.04 m²')
    expect(areaText(10_000_000, pixel(1, 'm'))).toBe('10 km²')
  })
})

describe('lengths', () => {
  const um = { x: 0.65e-6, y: 0.65e-6, unit: 'um' as const }
  const from = { x: 0, y: 0 }

  test('in the unit of the image, or in pixels', () => {
    expect(lengthOf(from, { x: 30, y: 40 }, um)).toBe('32.5 µm')
    expect(lengthOf(from, { x: 30, y: 40 }, null)).toBe('50 px')
    expect(lengthOf(from, { x: 3000, y: 4000 }, um)).toBe('3.25 mm')
    expect(lengthOf(from, { x: 100, y: 0 }, { x: 0.02, y: 0.02, unit: 'cm' })).toBe('200 cm')
    expect(lengthOf(from, { x: 1, y: 0 }, { x: 1, y: 3, unit: 'm' })).toBe('1 m')
    expect(lengthOf(from, { x: 0, y: 1 }, { x: 1, y: 3, unit: 'm' })).toBe('3 m')
  })

  test('the bar has a round length and fits', () => {
    for (let zoom = -7; zoom < 6; zoom += 0.37) {
      for (const pixel of [um, null, { x: 0.021, y: 0.021, unit: 'cm' as const }]) {
        const { width, text } = scaleBar({ x: 0, y: 0, zoom }, pixel, 120)
        expect(width).toBeGreaterThan(47)
        expect(width).toBeLessThanOrEqual(120.001)
        expect(text).toMatch(/^(0\.[125]|[125]0*|[125],000|[125]0,000) (px|nm|µm|mm|cm|m|km)$/)
      }
    }
  })
})
