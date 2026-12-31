import type { Outlines } from '../api/shapes'
import { type Size, type Spot, toFrame, toImage, type View } from './place'
import type { Skip } from './shapes'

// Where the names of regions are written: inside of each one, as long as there is room for them.

/** All that belongs to one region. */
export type Region = {
  row: number
  /** Its outlines are those from `first` up to `end` */
  first: number
  end: number
  left: number
  top: number
  right: number
  bottom: number
}

export function regionsOf({ rows }: Outlines, boxes: Float32Array): Region[] {
  const found: Region[] = []
  rows.forEach((row, ring) => {
    const [left = 0, top = 0, right = 0, bottom = 0] = boxes.subarray(4 * ring, 4 * ring + 4)
    const last = found.at(-1)
    if (last?.row !== row) {
      found.push({ row, first: ring, end: ring + 1, left, top, right, bottom })
      return
    }
    last.end = ring + 1
    last.left = Math.min(last.left, left)
    last.top = Math.min(last.top, top)
    last.right = Math.max(last.right, right)
    last.bottom = Math.max(last.bottom, bottom)
  })
  return found
}

const LETTER = 7 // pixels, about as wide as most of them
const BESIDE = 14 // pixels that a name needs in addition
const HIGH = 18

export type Name = { row: number; text: string } & Spot

/** Names in the window. One that has no room in its region is left out until the user comes closer. */
export function namesIn(
  outlines: Outlines,
  regions: Region[],
  texts: string[],
  view: View,
  frame: Size,
  skip?: Skip,
): Name[] {
  const names: Name[] = []
  for (const region of regions) {
    const text = texts[region.row] ?? ''
    if (!text || skip?.(region.row)) continue
    const [first, last] = [
      toFrame(view, frame, { x: region.left, y: region.top }),
      toFrame(view, frame, { x: region.right, y: region.bottom }),
    ]
    const [top, bottom] = [Math.max(first.y, 0), Math.min(last.y, frame.height)]
    if (bottom - top < HIGH) continue
    // In the middle of the region, or of what can be seen of it.
    const y = Math.min(bottom - HIGH / 2, Math.max(top + HIGH / 2, (first.y + last.y) / 2))
    const line = toImage(view, frame, { x: 0, y }).y
    const half = (text.length * LETTER + BESIDE) / 2
    const [from, to] = widest(outlines, region, line, (x) =>
      Math.min(frame.width, Math.max(0, toFrame(view, frame, { x, y: line }).x)),
    )
    if (to - from < 2 * half) continue
    names.push({ row: region.row, text, x: Math.min(to - half, Math.max(from + half, (first.x + last.x) / 2)), y })
  }
  return names
}

/** The same names on the upper edge of their regions, so that nothing is hidden inside. */
export function onEdge(names: Name[], outlines: Outlines, regions: Region[], view: View, frame: Size): Name[] {
  const byRow = new Map(regions.map((region) => [region.row, region]))
  return names.map((name) => {
    const region = byRow.get(name.row)
    const { x } = toImage(view, frame, name)
    const [edge] = region ? crossings(outlines, region, x, 'x') : []
    if (edge === undefined) return name
    return { ...name, y: Math.max(HIGH / 2 + 2, toFrame(view, frame, { x, y: edge }).y) }
  })
}

/** Where the outlines of a region cross a line on which x, or y, is `value`. In order. */
function crossings({ starts, points }: Outlines, region: Region, value: number, axis: 'x' | 'y'): number[] {
  const [fixed, free] = axis === 'x' ? [0, 1] : [1, 0]
  const found: number[] = []
  for (let ring = region.first; ring < region.end; ring += 1) {
    const [first, end] = [starts[ring] ?? 0, starts[ring + 1] ?? 0]
    for (let at = first, before = end - 1; at < end; before = at, at += 1) {
      const [one, other] = [points[2 * at + fixed] ?? 0, points[2 * before + fixed] ?? 0]
      if (one > value === other > value) continue
      const [from, to] = [points[2 * at + free] ?? 0, points[2 * before + free] ?? 0]
      found.push(((to - from) * (value - one)) / (other - one) + from)
    }
  }
  return found.sort((a, b) => a - b)
}

/** The longest part of a horizontal line that is inside, in pixels of the window. */
function widest(outlines: Outlines, region: Region, y: number, toWindow: (x: number) => number) {
  const found = crossings(outlines, region, y, 'y').map(toWindow)
  let best: [number, number] = [0, 0]
  for (let at = 0; at + 1 < found.length; at += 2) {
    const [from = 0, to = 0] = found.slice(at, at + 2)
    if (to - from > best[1] - best[0]) best = [from, to]
  }
  return best
}
