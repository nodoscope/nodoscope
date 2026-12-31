import { readFileSync } from 'node:fs'
import { describe, expect, test } from 'vitest'
import type { Area, Sheet } from '../api/contracts.gen'
import { areaOf, isRectangle, middleOf, mirrored, moved, rectangle, sideMoved, straight, turned } from './corners'
import { allDifferent, type Corner, divided, type Plot, plotsOf } from './plots'
import {
  areasOn,
  type Base,
  changeArea,
  imagesWith,
  leftOver,
  moveCorners,
  nothingIn,
  type Place,
  pointsOn,
  renamed,
  spread,
  withArea,
  withoutArea,
  withoutPoint,
  withoutSheets,
  withPoint,
} from './sheets'

const near = (corners: Corner[], digits = 6) => corners.map((corner) => corner.map((each) => +each.toFixed(digits)))

describe('plots', () => {
  type Example = { about: string; pixel?: Corner; areas: Area[]; names: string[]; corners: Record<string, Corner[]> }
  const examples: Example[] = JSON.parse(
    readFileSync(new URL('../../../tests/shared/plots.json', import.meta.url), 'utf-8'),
  )

  test.each(examples)('are those of the nodes: $about', ({ pixel = [1, 1], areas, names, corners }) => {
    const found = areas.flatMap((area, at) => plotsOf(area, pixel, at + 1))
    expect(allDifferent(found.map(({ name }) => name))).toEqual(names)
    for (const [at, wanted] of Object.entries(corners)) expect(near(found[Number(at)]?.corners ?? [])).toEqual(wanted)
  })

  test('need room between the gaps', () => {
    const area: Area = {
      corners: [[0, 0], [10, 0], [10, 10], [0, 10]], // biome-ignore format: one line is easier to read
      plots: { columns: 3, between_columns: 5 },
    }
    expect(divided(area, [1, 1])).toBe(null)
    expect(divided(area, [2, 2])).toHaveLength(3)
  })

  test('begin at another corner, and the lines between them stay', () => {
    const area: Area = {
      name: 'West',
      corners: [[0, 0], [60, 0], [60, 40], [0, 40]], // biome-ignore format: one line is easier to read
      plots: { rows: 2, columns: 3, between_columns: 6, between_rows: 2 },
    }
    const places = (plots: Plot[] | null) =>
      new Set(plots?.map(({ corners }) => JSON.stringify(near([middleOf(corners)]))))
    const first = (each: Area) => near(divided(each, [1, 1])?.[0]?.corners.slice(0, 1) ?? [])
    let now = area
    for (const corner of [
      [60, 0],
      [60, 40],
      [0, 40],
      [0, 0],
    ] as Corner[]) {
      now = turned(now)
      expect(first(now)).toEqual([corner])
      expect(places(divided(now, [1, 1]))).toEqual(places(divided(area, [1, 1])))
    }
    expect(now).toEqual(area)
    expect(first(mirrored(area))).toEqual([[60, 0]])
    expect(places(divided(mirrored(area), [1, 1]))).toEqual(places(divided(area, [1, 1])))
    expect(mirrored(mirrored(area))).toEqual(area)
  })
})

describe('a rectangle', () => {
  test('has right angles, on whichever side the last click is', () => {
    expect(near(rectangle([0, 0], [30, 40], [40, 45], null))).toEqual([
      [0, 0],
      [30, 40],
      [34, 37],
      [4, -3],
    ])
    expect(near(rectangle([0, 0], [10, 0], [3, -5], null))).toEqual([
      [0, 0],
      [10, 0],
      [10, -5],
      [0, -5],
    ])
  })

  test('has them on the ground, also if the pixels are not square', () => {
    const pixel = { x: 2, y: 1, unit: 'm' as const }
    const corners = rectangle([0, 0], [10, 20], [30, 0], pixel)
    const [one, two, three] = corners.map(([x, y]) => [x * pixel.x, y * pixel.y]) as [Corner, Corner, Corner]
    const product = (two[0] - one[0]) * (three[0] - two[0]) + (two[1] - one[1]) * (three[1] - two[1])
    expect(product).toBeCloseTo(0)
  })

  test('stays one when a side is moved, whichever way the pointer goes', () => {
    const turned: Corner[] = [[0, 0], [30, 40], [34, 37], [4, -3]] // biome-ignore format: one line is easier to read
    const wider = near(rectangle([0, 0], [30, 40], [42, 31], null))
    expect(near(sideMoved(turned, 2, [8, -6], null))).toEqual(wider)
    expect(near(sideMoved(turned, 2, [8 + 6, -6 + 8], null))).toEqual(wider)
    expect(near(sideMoved(turned, 3, [-3, -4], null))).toEqual([[-3, -4], [30, 40], [34, 37], [1, -7]]) // biome-ignore format: as above
    const pixel = { x: 2, y: 1, unit: 'm' as const }
    const flat = rectangle([0, 0], [10, 20], [30, 0], pixel)
    const [, two, three, four] = sideMoved(flat, 2, [5, 5], pixel).map(([x, y]) => [x * pixel.x, y * pixel.y])
    const along = (at: 0 | 1) => (three?.[at] ?? 0) - (two?.[at] ?? 0)
    const back = (at: 0 | 1) => (four?.[at] ?? 0) - (three?.[at] ?? 0)
    expect(along(0) * back(0) + along(1) * back(1)).toBeCloseTo(0)
  })

  test('is one as long as its angles are right on the ground', () => {
    const pixel = { x: 2, y: 1, unit: 'm' as const }
    const corners = rectangle([0, 0], [10, 20], [30, 0], pixel)
    expect(isRectangle(corners, pixel)).toBe(true)
    expect(isRectangle(corners, null)).toBe(false)
    expect(isRectangle([...corners, [0, 1]], pixel)).toBe(false)
    expect(isRectangle(moved({ kind: 'corner', at: 1 }, corners, [0.1, 0], pixel), pixel)).toBe(true)
    expect(isRectangle(moved({ kind: 'corner', at: 1 }, corners, [3, 0], pixel), pixel)).toBe(false)
  })

  test('can be moved as a whole, by a corner, and get one more', () => {
    const corners: Corner[] = [[0, 0], [10, 0], [10, 6], [0, 6]] // biome-ignore format: one line is easier to read
    expect(moved({ kind: 'all', at: 0 }, corners, [1, 2], null)[2]).toEqual([11, 8])
    expect(moved({ kind: 'corner', at: 3 }, corners, [1, 2], null)).toEqual([...corners.slice(0, 3), [1, 8]])
    expect(moved({ kind: 'more', at: 0 }, corners, [0, -4], null)).toEqual([[0, 0], [5, -4], ...corners.slice(1)])
    expect(moved({ kind: 'more', at: 3 }, corners, [-4, 0], null)).toEqual([...corners, [-4, 3]])
  })

  test('has sides in steps of 45 degrees if the user wants that', () => {
    expect(near([straight([0, 0], [10, 1], null)], 2)).toEqual([[10.05, 0]])
    expect(near([straight([5, 5], [5.2, -4], null)], 1)).toEqual([[5, -4]])
  })

  test('has a size and a middle', () => {
    const far: Corner[] = [[1e6, 1e6], [1e6 + 4, 1e6], [1e6 + 4, 1e6 + 2], [1e6, 1e6 + 2]] // biome-ignore format: as above
    expect(areaOf(far)).toBe(8)
    expect(middleOf(far)).toEqual([1e6 + 2, 1e6 + 1])
    expect(middleOf([[0, 0], [2, 0], [4, 0]])).toEqual([2, 0]) // biome-ignore format: as above
  })
})

const photo: Base = {
  key: 'one',
  width: 400,
  height: 300,
  pixel: null,
  ground: null,
  several: true,
  names: ['one', 'two', 'three'],
}
const field: Base = {
  key: 'may.tif',
  width: 1000,
  height: 800,
  pixel: { x: 0.04, y: 0.04, unit: 'cm' },
  ground: { crs: 'EPSG:32630', transform: [0.04, 0, 420000, 0, -0.04, 4580000] },
  several: false,
  names: ['may.tif'],
}
const TRIANGLE: Area = { corners: [[10, 20], [30, 20], [10, 60]] } // biome-ignore format: one line is easier to read

const add = (sheets: Sheet[], base: Base, everywhere = false, area = TRIANGLE) =>
  withArea(sheets, base, area, everywhere)

describe('areas', () => {
  test('on a map keep their place on the ground, for the next flight as well', () => {
    const [sheets, place] = add([], field)
    expect(place).toEqual({ sheet: 0, area: 0 })
    expect(sheets).toEqual([
      { crs: 'EPSG:32630', areas: [{ corners: [[420000.4, 4579999.2], [420001.2, 4579999.2], [420000.4, 4579997.6]] }] }, // biome-ignore format: as above
    ])
    const next = {
      ...field,
      key: 'june.tif',
      ground: { crs: 'EPSG:32630', transform: [0.02, 0, 419990, 0, -0.02, 4580010] },
    }
    const [found] = areasOn(sheets, next).drawn
    expect(near(found?.area.corners ?? [], 3)).toEqual([
      [520, 540],
      [560, 540],
      [520, 620],
    ])
    expect(areasOn(sheets, { ...next, ground: { crs: 'EPSG:25830', transform: next.ground.transform } })).toEqual({
      drawn: [],
      lost: [{ sheet: 0, why: 'projection', areas: 1, points: 0, size: null }],
    })
  })

  test('on photos belong to one of them, or to all', () => {
    const [mine] = add([], photo)
    expect(mine).toEqual([{ item: 'one', size: [400, 300], areas: [TRIANGLE] }])
    const [both] = add(mine, photo, true)
    expect(both).toHaveLength(2)
    expect(areasOn(both, photo).drawn.map(({ number, everywhere }) => [number, everywhere])).toEqual([
      [1, false],
      [2, true],
    ])
    expect(areasOn(both, { ...photo, key: 'two' }).drawn).toHaveLength(1)
    expect(areasOn(both, { ...photo, key: 'two', width: 300 }).lost).toMatchObject([{ why: 'size', size: [400, 300] }])
    expect(add([], { ...photo, several: false })[0]).toEqual([{ size: [400, 300], areas: [TRIANGLE] }])
  })

  test('can belong to all images later, and to one again', () => {
    const [sheets] = add(add([], photo)[0], photo)
    const [first, there] = spread(sheets, photo, { sheet: 0, area: 0 }, true)
    expect(first.map(({ item, areas }) => [item, areas?.length])).toEqual([
      ['one', 1],
      [undefined, 1],
    ])
    expect(there).toEqual({ sheet: 1, area: 0 })
    const [second, last] = spread(first, photo, { sheet: 0, area: 0 }, true)
    expect(second.map(({ item, areas }) => [item, areas?.length])).toEqual([[undefined, 2]])
    expect(last).toEqual({ sheet: 0, area: 1 })
    expect(spread(second, photo, last, false)[0].map(({ item }) => item)).toEqual([undefined, 'one'])
  })

  test('move one corner at a time, and the others stay exactly where they are', () => {
    const exact: Sheet[] = [{ crs: 'EPSG:32630', areas: [{ name: 'A', corners: [[420000.123456, 4579990], [420010, 4579990], [420010, 4579980]] }] }] // biome-ignore format: as above
    const place: Place = { sheet: 0, area: 0 }
    const corners = areasOn(exact, field).drawn[0]?.area.corners ?? []
    const moved = moveCorners(exact, field, place, [...corners.slice(0, 2), [500, 700]])
    expect(moved[0]?.areas?.[0]).toEqual({
      name: 'A',
      corners: [[420000.123456, 4579990], [420010, 4579990], [420020, 4579972]], // biome-ignore format: as above
    })
    expect(exact[0]?.areas?.[0]?.corners[2]).toEqual([420010, 4579980]) // undo needs the old one
  })

  test('leave nothing behind', () => {
    const [sheets, place] = add([], field)
    expect(withoutArea(sheets, place)).toEqual([])
    const [two] = add(sheets, field)
    expect(withoutArea(two, place)[0]?.areas).toHaveLength(1)
    expect(changeArea(two, place, (old) => ({ ...old, name: 'North' }))[0]?.areas?.[0]?.name).toBe('North')
  })
})

describe('points', () => {
  test('belong to one image, and are taken away again', () => {
    expect(pointsOn([], photo).points).toBe(null) // nobody has looked
    let sheets = withPoint(withPoint([], photo, [10.123, 20.987]), photo, [30, 40])
    expect(sheets).toEqual([{ item: 'one', size: [400, 300], points: [[10.12, 20.99], [30, 40]] }]) // biome-ignore format: as above
    expect(pointsOn(sheets, { ...photo, key: 'two' }).points).toBe(null)
    sheets = withoutPoint(withoutPoint(sheets, photo, 0), photo, 0)
    expect(pointsOn(sheets, photo).points).toEqual([]) // somebody has looked
    expect(withPoint([], { ...field, several: false }, [0, 0])).toEqual([
      { item: 'may.tif', crs: 'EPSG:32630', points: [[420000, 4580000]] },
    ])
  })

  test('are counted through all sheets of the image', () => {
    const size: [number, number] = [400, 300]
    const sheets: Sheet[] = [
      { item: 'one', size, points: [[1, 1], [2, 2]] }, // biome-ignore format: as above
      { item: 'two', size, points: [[3, 3]] },
      { size, points: [[4, 4]] },
    ]
    expect(pointsOn(sheets, photo).points).toEqual([[1, 1], [2, 2], [4, 4]]) // biome-ignore format: as above
    const less = withoutPoint(sheets, photo, 2)
    expect(less.map(({ points }) => points?.length)).toEqual([2, 1, 0])
  })

  test('are not the only way to say that somebody has looked', () => {
    const empty = nothingIn([], photo, null, true)
    expect(empty).toEqual([{ item: 'one', size: [400, 300], points: [] }])
    expect(nothingIn(empty, photo, null, false)).toEqual([])
    const looked = nothingIn(nothingIn([], photo, 'A1', true), photo, 'B1', true)
    expect(pointsOn(looked, photo)).toMatchObject({ points: [], none: ['A1', 'B1'] })
    expect(pointsOn(withPoint(looked, photo, [5, 5], ['A1']), photo).none).toEqual(['B1']) // there is something after all
    expect(pointsOn(nothingIn(looked, photo, 'B1', false), photo).none).toEqual(['A1'])
  })
})

describe('drawings for images that have another name now', () => {
  const size: [number, number] = [400, 300]
  const old: Sheet = { item: 'old', size, points: [[1, 1], [2, 2]] } // biome-ignore format: one line is easier to read
  const mine: Sheet = { item: 'two', size, points: [[3, 3]] }

  test('are found, and belong to the image after all if the user says so', () => {
    expect(leftOver([mine], photo)).toBe(null)
    expect(leftOver([mine, old], { ...photo, names: null })).toBe(null) // nobody knows yet
    const left = leftOver([mine, old], photo)
    expect(left).toEqual({ sheets: [1], images: ['old'], areas: 0, points: 2, fits: true })
    expect(pointsOn(renamed([mine, old], left?.sheets ?? [], photo), photo).points).toEqual(old.points)
    expect(withoutSheets([mine, old], left?.sheets ?? [])).toEqual([mine])
  })

  test('stay out if nobody can know their place', () => {
    expect(leftOver([{ ...old, size: [10, 10] }], photo)?.fits).toBe(false)
    expect(leftOver([old, { ...old, item: 'older' }], photo)).toMatchObject({ images: ['old', 'older'], fits: false })
    expect(leftOver([{ item: 'april.tif', crs: 'EPSG:4326', points: [] }], field)?.fits).toBe(true) // a run finds it
  })

  test('do not count as images on which somebody has counted', () => {
    expect(imagesWith([mine, old], photo)).toBe(1)
    expect(imagesWith([mine, { size, points: [] }], photo)).toBe(3)
  })
})
