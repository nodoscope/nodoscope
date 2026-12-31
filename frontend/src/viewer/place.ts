import type { PixelSize } from '../api/contracts.gen'
import { show, t } from '../i18n'

// What the window shows of the image, and how to get from one to the other.

export type Size = { width: number; height: number }

/** The pixel of the image in the middle of the window. At zoom 0 one pixel of the image is one on the screen, and each
 * step doubles that. */
export type View = { x: number; y: number; zoom: number }

const EDGE = 12 // pixels around an image that fits into the window
const CLOSE = 5 // zoom at which a pixel of the image is 32 pixels wide

export const scaleOf = (view: View): number => 2 ** view.zoom

/** The whole image. A small one isn't made larger than its pixels allow. */
export function fitted(image: Size, frame: Size): View {
  const [across, down] = [Math.max(1, frame.width - 2 * EDGE), Math.max(1, frame.height - 2 * EDGE)]
  const zoom = Math.log2(Math.min(across / image.width, down / image.height))
  return { x: image.width / 2, y: image.height / 2, zoom: Math.min(zoom, CLOSE) }
}

export function limits(image: Size, frame: Size): { least: number; most: number } {
  const { zoom } = fitted(image, frame)
  return { least: zoom - 1, most: Math.max(CLOSE, zoom + 1) }
}

/** The middle of the window stays on the image, so nobody gets lost beside it. */
export function kept(view: View, image: Size, frame: Size): View {
  const { least, most } = limits(image, frame)
  return {
    x: Math.min(image.width, Math.max(0, view.x)),
    y: Math.min(image.height, Math.max(0, view.y)),
    zoom: Math.min(most, Math.max(least, view.zoom)),
  }
}

export type Spot = { x: number; y: number }

export const toImage = (view: View, frame: Size, at: Spot): Spot => ({
  x: view.x + (at.x - frame.width / 2) / scaleOf(view),
  y: view.y + (at.y - frame.height / 2) / scaleOf(view),
})

export const toFrame = (view: View, frame: Size, at: Spot): Spot => ({
  x: frame.width / 2 + (at.x - view.x) * scaleOf(view),
  y: frame.height / 2 + (at.y - view.y) * scaleOf(view),
})

/** Zooms in or out while this point of the window stays where it is. */
export function zoomed(view: View, frame: Size, zoom: number, at = { x: frame.width / 2, y: frame.height / 2 }): View {
  const fixed = toImage(view, frame, at)
  const scale = 2 ** zoom
  return { x: fixed.x - (at.x - frame.width / 2) / scale, y: fixed.y - (at.y - frame.height / 2) / scale, zoom }
}

const SMALL = 24 // pixels on the screen. A smaller object is hard to see
const GOOD = 90
const BORDER = 0.12 // of the window. An object so close to its edge is moved, unless the image ends there too

/**
 * Where an object can be seen well. `size` is its longer side in pixels of the image. The view stays as it is if that is
 * good enough, and wastes little of the window on what is beside the image.
 */
export function viewOf(at: Spot, size: number, view: View, image: Size, frame: Size): View {
  const seen = size * scaleOf(view)
  const wanted = seen < SMALL ? GOOD : Math.min(seen, 0.8 * Math.min(frame.width, frame.height))
  const zoom = wanted === seen ? view.zoom : Math.min(limits(image, frame).most, Math.log2(wanted / size))
  /** The middle of the window, in one direction. */
  const middle = (spot: number, now: number, whole: number, window: number) => {
    const [half, inner] = [0.5, 0.5 - BORDER].map((share) => (share * window) / 2 ** zoom) as [number, number]
    const away = spot - now
    const ends = away < 0 ? now - half <= 0 : now + half >= whole
    if (zoom === view.zoom && Math.abs(away) < (ends ? half : inner)) return now
    return inner > whole - inner ? whole / 2 : Math.min(whole - inner, Math.max(inner, spot))
  }
  return {
    x: middle(at.x, view.x, image.width, frame.width),
    y: middle(at.y, view.y, image.height, frame.height),
    zoom,
  }
}

const FILLED = 0.85 // of the window

/** A part of the image fills the window, so that everything in it can be seen well. */
export function viewOfPart(left: number, top: number, right: number, bottom: number, frame: Size): View {
  const across = Math.min(frame.width / (right - left), frame.height / (bottom - top))
  return { x: (left + right) / 2, y: (top + bottom) / 2, zoom: Math.min(CLOSE, Math.log2(FILLED * across)) }
}

/** On the way from one view to another. If the zoom changes, one point of the window stays where it is, so it looks like
 * going straight to the goal. `done` goes from 0 to 1. */
export function between(from: View, to: View, done: number): View {
  const zoom = from.zoom + done * (to.zoom - from.zoom)
  const [first, now, last] = [2 ** -from.zoom, 2 ** -zoom, 2 ** -to.zoom]
  const way = Math.abs(to.zoom - from.zoom) < 1e-6 ? done : (first - now) / (first - last)
  return { x: from.x + way * (to.x - from.x), y: from.y + way * (to.y - from.y), zoom }
}

/**
 * The part of the image for which outlines are loaded: what is in sight and some more, in large steps, so that a small
 * movement needs nothing new.
 */
export function boxAround(view: View, frame: Size): [number, number, number, number] {
  const [across, down] = [frame.width / scaleOf(view), frame.height / scaleOf(view)]
  const step = 2 ** Math.ceil(Math.log2(Math.max(across, down) / 2))
  return [
    Math.floor((view.x - across / 2) / step) * step,
    Math.floor((view.y - down / 2) / step) * step,
    Math.ceil((view.x + across / 2) / step) * step,
    Math.ceil((view.y + down / 2) / step) * step,
  ]
}

// --- places on the ground ---

/**
 * Longitude and latitude at a point of the image, or null beside it. `places` are those of a grid from corner to corner,
 * as the server sends them.
 */
export function onEarth(places: number[], { width, height }: Size, at: Spot): { east: number; north: number } | null {
  if (at.x < 0 || at.y < 0 || at.x > width || at.y > height) return null
  const count = Math.round(Math.sqrt(places.length / 2))
  const [across, down] = [(at.x / width) * (count - 1), (at.y / height) * (count - 1)]
  const [column, row] = [Math.min(count - 2, Math.floor(across)), Math.min(count - 2, Math.floor(down))]
  const [right, low] = [across - column, down - row]
  const value = (which: 0 | 1) => {
    const corner = (x: number, y: number) => places[2 * ((row + y) * count + column + x) + which] ?? 0
    const above = corner(0, 0) * (1 - right) + corner(1, 0) * right
    return above * (1 - low) + (corner(0, 1) * (1 - right) + corner(1, 1) * right) * low
  }
  return { east: ((((value(0) + 180) % 360) + 360) % 360) - 180, north: value(1) }
}

/** "37.123456° N, 3.123456° W". The last digit stands for about 10 cm. */
export const earthText = ({ east, north }: { east: number; north: number }): string =>
  t('place.earth', {
    latitude: t(north < 0 ? 'place.south' : 'place.north', { degrees: Math.abs(north).toFixed(6) }),
    longitude: t(east < 0 ? 'place.west' : 'place.east', { degrees: Math.abs(east).toFixed(6) }),
  })

// --- lengths ---

const METRES: [string, number][] = [
  ['nm', 1e-9],
  ['µm', 1e-6],
  ['mm', 1e-3],
  ['cm', 1e-2],
  ['m', 1],
  ['km', 1e3],
]

/** In the unit that people chose for the image, unless the number would become very long or very small. */
function unitFor(metres: number, wanted: string): [string, number] {
  const usual = METRES.findIndex(([name]) => name === wanted.replace('um', 'µm'))
  const good = (at: number) => {
    const value = metres / (METRES[at]?.[1] ?? 1)
    return value >= 0.1 && value < 1000
  }
  const near = METRES.map((_, at) => at).sort((a, b) => Math.abs(a - usual) - Math.abs(b - usual))
  return METRES[near.find(good) ?? usual] ?? ['m', 1]
}

/** "12.3 µm", or "12.3 px" if the size of a pixel isn't known. */
export function lengthOf(from: Spot, to: Spot, pixel: PixelSize | null): string {
  const [across, down] = [to.x - from.x, to.y - from.y]
  if (!pixel) return t('length', { n: show(Number(Math.hypot(across, down).toPrecision(4))), unit: 'px' })
  const metres = Math.hypot(across * pixel.x, down * pixel.y)
  const [unit, size] = unitFor(metres, pixel.unit)
  return t('length', { n: show(Number((metres / size).toPrecision(4))), unit })
}

/** "453 m²", or "453 px" if the size of a pixel isn't known. `area` is in pixels. */
export function areaText(area: number, pixel: PixelSize | null): string {
  if (!pixel) return t('length', { n: show(Number(area.toPrecision(4))), unit: 'px' })
  const metres = area * pixel.x * pixel.y
  const [unit, size] = unitFor(Math.sqrt(metres), pixel.unit)
  return t('length', { n: show(Number((metres / size ** 2).toPrecision(4))), unit: `${unit}²` })
}

/** "12.5 m × 8 m": the first side of a shape, and the next one. */
export function sidesText(corners: [number, number][], pixel: PixelSize | null): string {
  const [one, two, three] = corners.map(([x, y]) => ({ x, y }))
  if (!one || !two || !three) return ''
  return t('draw.size', { width: lengthOf(one, two, pixel), height: lengthOf(two, three, pixel) })
}

/** A bar of a round length that is at most `most` pixels wide on the screen. */
export function scaleBar(view: View, pixel: PixelSize | null, most: number): { width: number; text: string } {
  const perPixel = (pixel?.x ?? 1) / scaleOf(view) // length of one pixel of the screen
  const longest = most * perPixel
  const [unit, size] = pixel ? unitFor(longest, pixel.unit) : ['px', 1]
  const power = 10 ** Math.floor(Math.log10(longest / size))
  const length = Math.max(
    ...[1, 2, 5].map((step) => step * power).filter((each) => each * size <= longest * (1 + 1e-9)),
  )
  return { width: (length * size) / perPixel, text: t('length', { n: show(length), unit }) }
}
