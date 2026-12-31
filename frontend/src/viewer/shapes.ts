import type { Outlines } from '../api/shapes'
import type { Size } from './place'

// Which object is at a point. The page answers this by itself: it is faster than asking the graphics chip, and it works
// the same without one.

/** Left, top, right and bottom of every outline. */
export function boxesOf({ rows, starts, points }: Outlines): Float32Array {
  const boxes = new Float32Array(4 * rows.length)
  for (let ring = 0; ring < rows.length; ring += 1) {
    let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity]
    for (let at = starts[ring] ?? 0; at < (starts[ring + 1] ?? 0); at += 1) {
      const [x, y] = [points[2 * at] ?? 0, points[2 * at + 1] ?? 0]
      left = Math.min(left, x)
      right = Math.max(right, x)
      top = Math.min(top, y)
      bottom = Math.max(bottom, y)
    }
    boxes.set([left, top, right, bottom], 4 * ring)
  }
  return boxes
}

const NONE = -1

/** The row of the object at this place, or -1. If several overlap, the smallest one: it couldn't be reached otherwise. */
export function objectAt(outlines: Outlines, boxes: Float32Array, x: number, y: number, skip?: Skip): number {
  const { rows } = outlines
  let [found, smallest] = [NONE, Infinity]
  for (let ring = 0; ring < rows.length; ) {
    const row = rows[ring] ?? 0
    let [inside, size] = [false, 0]
    // All outlines of one object follow each other. A hole turns inside into outside.
    for (; ring < rows.length && rows[ring] === row; ring += 1) {
      const [left = 0, top = 0, right = 0, bottom = 0] = boxes.subarray(4 * ring, 4 * ring + 4)
      size = Math.max(size, (right - left) * (bottom - top))
      if (x >= left && x <= right && y >= top && y <= bottom && contains(outlines, ring, x, y)) inside = !inside
    }
    if (inside && size < smallest && !skip?.(row)) [found, smallest] = [row, size]
  }
  return found
}

/** Rows that can't be seen. */
export type Skip = (row: number) => boolean

function contains({ starts, points }: Outlines, ring: number, x: number, y: number): boolean {
  const [first, end] = [starts[ring] ?? 0, starts[ring + 1] ?? 0]
  let inside = false
  for (let at = first, before = end - 1; at < end; before = at, at += 1) {
    const [ax, ay] = [points[2 * at] ?? 0, points[2 * at + 1] ?? 0]
    const [bx, by] = [points[2 * before] ?? 0, points[2 * before + 1] ?? 0]
    if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) inside = !inside
  }
  return inside
}

/**
 * The rows of all regions that hold this point, in their order. On the border between two of them it belongs to the first
 * one, as in the results.
 */
export function rowsAt(outlines: Outlines, boxes: Float32Array, x: number, y: number): number[] {
  const { rows } = outlines
  const found: number[] = []
  let touched = NONE
  for (let ring = 0; ring < rows.length; ) {
    const row = rows[ring] ?? 0
    let [inside, border] = [false, false]
    for (; ring < rows.length && rows[ring] === row; ring += 1) {
      const [left = 0, top = 0, right = 0, bottom = 0] = boxes.subarray(4 * ring, 4 * ring + 4)
      if (x < left || x > right || y < top || y > bottom) continue
      border ||= isOnLine(outlines, ring, x, y)
      if (contains(outlines, ring, x, y)) inside = !inside
    }
    if (border && touched === NONE) touched = row
    if (inside && !border) found.push(row)
  }
  return found.length || touched === NONE ? found : [touched]
}

function isOnLine({ starts, points }: Outlines, ring: number, x: number, y: number): boolean {
  for (let at = (starts[ring] ?? 0) + 1; at < (starts[ring + 1] ?? 0); at += 1) {
    const [ax = 0, ay = 0, bx = 0, by = 0] = points.subarray(2 * at - 2, 2 * at + 2)
    if ((bx - ax) * (y - ay) !== (by - ay) * (x - ax)) continue
    if (x >= Math.min(ax, bx) && x <= Math.max(ax, bx) && y >= Math.min(ay, by) && y <= Math.max(ay, by)) return true
  }
  return false
}

/** Shapes that the page itself knows. Each one gets the row of its place in the list. `closed`: back to the first corner. */
export function fromCorners(shapes: [number, number][][], closed = true): Outlines {
  const lines = shapes.map((corners) => (closed ? [...corners, ...corners.slice(0, 1)] : corners))
  const starts = new Uint32Array(lines.length + 1)
  lines.forEach((line, at) => {
    starts[at + 1] = (starts[at] ?? 0) + line.length
  })
  return { rows: Uint32Array.from(lines.keys()), starts, points: Float32Array.from(lines.flat(2)), more: false }
}

/** Each piece of an object with its holes, as lists of points. */
export function polygonsOf(outlines: Outlines): { row: number; rings: [number, number][][] }[] {
  const { rows, starts, points } = outlines
  const pieces: { row: number; rings: [number, number][][]; outer: number }[] = []
  rows.forEach((row, ring) => {
    const [first, end] = [starts[ring] ?? 0, starts[ring + 1] ?? 0]
    const place = (at: number): [number, number] => [points[2 * at] ?? 0, points[2 * at + 1] ?? 0]
    const line = Array.from({ length: end - first }, (_, at) => place(first + at))
    const last = pieces.at(-1)
    // The holes of a piece come right after it.
    if (last?.row === row && contains(outlines, last.outer, ...place(first))) last.rings.push(line)
    else pieces.push({ row, rings: [line], outer: ring })
  })
  return pieces
}

/** How wide most objects are, in pixels of the image. */
export function usualSize(boxes: Float32Array): number {
  const sizes = new Float32Array(boxes.length / 4)
  for (let ring = 0; ring < sizes.length; ring += 1) {
    const [left = 0, top = 0, right = 0, bottom = 0] = boxes.subarray(4 * ring, 4 * ring + 4)
    sizes[ring] = Math.sqrt((right - left) * (bottom - top))
  }
  return sizes.sort()[sizes.length >> 1] ?? 0
}

/** The nearest point that isn't further away than `reach`, or -1. */
export function nearest(points: Float32Array, x: number, y: number, reach: number, skip?: Skip): number {
  let [found, least] = [NONE, reach * reach]
  for (let row = 0; 2 * row < points.length; row += 1) {
    const [across, down] = [(points[2 * row] ?? 0) - x, (points[2 * row + 1] ?? 0) - y]
    const distance = across * across + down * down // a row without a place is NaN, which is never less
    if (distance <= least && !skip?.(row)) [found, least] = [row, distance]
  }
  return found
}

/** Only the outlines of these rows, and which row each one belongs to. */
export function only({ rows, starts, points, more }: Outlines, wanted: (row: number) => boolean): Outlines {
  const rings = [...rows.keys()].filter((ring) => wanted(rows[ring] ?? 0))
  const lengths = rings.map((ring) => (starts[ring + 1] ?? 0) - (starts[ring] ?? 0))
  const newStarts = new Uint32Array(rings.length + 1)
  lengths.forEach((length, index) => {
    newStarts[index + 1] = (newStarts[index] ?? 0) + length
  })
  const newPoints = new Float32Array(2 * (newStarts[rings.length] ?? 0))
  rings.forEach((ring, index) => {
    newPoints.set(points.subarray(2 * (starts[ring] ?? 0), 2 * (starts[ring + 1] ?? 0)), 2 * (newStarts[index] ?? 0))
  })
  return { rows: Uint32Array.from(rings, (ring) => rows[ring] ?? 0), starts: newStarts, points: newPoints, more }
}

export type Density = { columns: number; rows: number; counts: Uint32Array; most: number }

/** How many objects are in each square. They are about `side` pixels wide, and fill the image exactly. */
export function densityOf(points: Float32Array, { width, height }: Size, side: number, skip?: Skip): Density {
  const [columns, rows] = [Math.max(1, Math.round(width / side)), Math.max(1, Math.round(height / side))]
  const counts = new Uint32Array(columns * rows)
  let most = 0
  for (let row = 0; 2 * row < points.length; row += 1) {
    const [x, y] = [points[2 * row] ?? 0, points[2 * row + 1] ?? 0]
    if (!(x >= 0 && y >= 0) || skip?.(row)) continue
    const [column, line] = [Math.floor((x / width) * columns), Math.floor((y / height) * rows)]
    const at = Math.min(rows - 1, line) * columns + Math.min(columns - 1, column)
    const count = (counts[at] ?? 0) + 1
    counts[at] = count
    most = Math.max(most, count)
  }
  return { columns, rows, counts, most }
}
