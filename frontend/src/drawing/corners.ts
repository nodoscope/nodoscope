import type { Area, PixelSize } from '../api/contracts.gen'
import type { Corner } from './plots'

// Shapes while the user draws them. All places are in pixels of the image. If its pixels aren't square, right angles are
// those on the ground.

const sizeOf = (pixel: PixelSize | null): Corner => (pixel ? [pixel.x, pixel.y] : [1, 1])

const STEP = Math.PI / 4

/** The same length, but only in steps of 45 degrees. */
export function straight(from: Corner, to: Corner, pixel: PixelSize | null): Corner {
  const [wide, high] = sizeOf(pixel)
  const [across, down] = [(to[0] - from[0]) * wide, (to[1] - from[1]) * high]
  const angle = Math.round(Math.atan2(down, across) / STEP) * STEP
  const length = Math.hypot(across, down)
  return [from[0] + (Math.cos(angle) * length) / wide, from[1] + (Math.sin(angle) * length) / high]
}

/** A rectangle with one side from `from` to `to`. The opposite side goes through `at`. */
export function rectangle(from: Corner, to: Corner, at: Corner, pixel: PixelSize | null): Corner[] {
  const [wide, high] = sizeOf(pixel)
  const [across, down] = [(to[0] - from[0]) * wide, (to[1] - from[1]) * high]
  const length = Math.hypot(across, down) || 1
  const [right, low] = [-down / length, across / length] // at a right angle to the side
  const width = (at[0] - to[0]) * wide * right + (at[1] - to[1]) * high * low
  const [x, y] = [(width * right) / wide, (width * low) / high]
  return [from, to, [to[0] + x, to[1] + y], [from[0] + x, from[1] + y]]
}

/** The side from corner `at` to the next one, moved at a right angle to itself. So a rectangle stays one. */
export function sideMoved(corners: Corner[], at: number, by: Corner, pixel: PixelSize | null): Corner[] {
  const after = (at + 1) % corners.length
  const [from, to] = [corners[at], corners[after]]
  if (!from || !to) return corners
  const [wide, high] = sizeOf(pixel)
  const [across, down] = [(to[0] - from[0]) * wide, (to[1] - from[1]) * high]
  const length = Math.hypot(across, down) || 1
  const [right, low] = [-down / length, across / length]
  const way = by[0] * wide * right + by[1] * high * low
  const [x, y] = [(way * right) / wide, (way * low) / high]
  return corners.map((corner, index) => (index === at || index === after ? [corner[0] + x, corner[1] + y] : corner))
}

/** What the user can take hold of, to change an area: a corner, a side, all of it, or a side that gets one more corner. */
export type Grip = { kind: 'corner' | 'side' | 'more' | 'all'; at: number }

export function moved({ kind, at }: Grip, corners: Corner[], by: Corner, pixel: PixelSize | null): Corner[] {
  const shift = ([x, y]: Corner): Corner => [x + by[0], y + by[1]]
  if (kind === 'side') return sideMoved(corners, at, by, pixel)
  if (kind === 'more') return [...corners.slice(0, at + 1), shift(halfway(corners, at)), ...corners.slice(at + 1)]
  return corners.map((corner, index) => (kind === 'all' || index === at ? shift(corner) : corner))
}

/** The middle of the side from corner `at` to the next one. */
export function halfway(corners: Corner[], at: number): Corner {
  const [[ax, ay], [bx, by]] = [corners[at] ?? [0, 0], corners[(at + 1) % corners.length] ?? [0, 0]]
  return [(ax + bx) / 2, (ay + by) / 2]
}

const SQUARE = 0.02 // cosine of an angle that people see as a right one: a good degree more or less

/** Four right angles on the ground. */
export function isRectangle(corners: Corner[], pixel: PixelSize | null): boolean {
  const [wide, high] = sizeOf(pixel)
  const side = (at: number): Corner => {
    const [[ax, ay], [bx, by]] = [corners[at % 4] ?? [0, 0], corners[(at + 1) % 4] ?? [0, 0]]
    return [(bx - ax) * wide, (by - ay) * high]
  }
  const isRight = (at: number) => {
    const [[ax, ay], [bx, by]] = [side(at), side(at + 1)]
    return Math.abs(ax * bx + ay * by) <= SQUARE * Math.hypot(ax, ay) * Math.hypot(bx, by)
  }
  return corners.length === 4 && [0, 1, 2, 3].every(isRight)
}

/** In square pixels, without a sign. */
export function areaOf(corners: Corner[]): number {
  let twice = 0
  corners.forEach(([x, y], at) => {
    const [nextX, nextY] = corners[(at + 1) % corners.length] ?? [0, 0]
    twice += x * nextY - nextX * y
  })
  return Math.abs(twice) / 2
}

/** Where people expect the middle: that of the area, or if it has none, that of its corners. */
export function middleOf(corners: Corner[]): Corner {
  const [first] = corners
  if (!first) return [0, 0]
  let [twice, x, y] = [0, 0, 0]
  corners.forEach((corner, at) => {
    const next = corners[(at + 1) % corners.length] ?? first
    // From the first corner, because numbers with many digits lose the last ones.
    const [ax, ay, bx, by] = [corner[0] - first[0], corner[1] - first[1], next[0] - first[0], next[1] - first[1]]
    const cross = ax * by - bx * ay
    twice += cross
    x += (ax + bx) * cross
    y += (ay + by) * cross
  })
  if (Math.abs(twice) > 1e-9) return [first[0] + x / (3 * twice), first[1] + y / (3 * twice)]
  const mean = (axis: 0 | 1) => corners.reduce((sum, corner) => sum + corner[axis], 0) / corners.length
  return [mean(0), mean(1)]
}

// --- the plots of a divided area ---

/** The first plot is at the next corner. The lines between the plots stay where they are. */
export function turned(area: Area): Area {
  const { rows = 1, columns = 1, between_rows = 0, between_columns = 0, ...names } = area.plots ?? {}
  const now = { ...names, rows: columns, columns: rows, between_rows: between_columns, between_columns: between_rows }
  return { ...area, corners: [...area.corners.slice(1), ...area.corners.slice(0, 1)], plots: now }
}

/** The plots of a row are counted from its other end. */
export function mirrored(area: Area): Area {
  const [one, two, three, four] = area.corners
  return one && two && three && four ? { ...area, corners: [two, one, four, three] } : area
}
