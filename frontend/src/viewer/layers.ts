import type { Layer } from '@deck.gl/core'
import { TileLayer } from '@deck.gl/geo-layers'
import { BitmapLayer, LineLayer, PathLayer, ScatterplotLayer, SolidPolygonLayer } from '@deck.gl/layers'
import { type Look, tileOf } from '../api/artifacts'
import type { Pyramid } from '../api/contracts.gen'
import type { Outlines } from '../api/shapes'
import { type Colours, crowdPicture, PLAIN } from './colours'
import type { Size, Spot } from './place'
import { type Density, polygonsOf } from './shapes'

// What deck.gl draws. Everything is given to it as plain lists of numbers, which is much faster than one object per
// outline. It never has to find what is under the pointer: shapes.ts does that.

const EDGE = [0, 0, 0, 130] as const // around every line, so that it can be seen on any image

// --- images ---

type Tiles = { id: string; about: Pyramid; look?: Look; onTrouble: (problem: unknown) => void }

/** An image or labels, in tiles of the size that fits the zoom. */
export function tiles(name: 'image' | 'labels', things: Tiles): Layer[] {
  const { levels, gaps } = things.about
  // The whole image in one tile stays below, so that no place is empty until its own tiles have arrived. In an image with
  // gaps it would be visible through them: a coarse seam along the edge of a map.
  return name === 'image' && levels > 1 && !gaps
    ? [tileLayer('whole', things, 1 - levels), tileLayer(name, things, 0)]
    : [tileLayer(name, things, 0)]
}

/** For pictures whose colours are multiplied by their opacity already. deck.gl would do it once more. */
const MULTIPLIED = {
  blendColorOperation: 'add', // without an operation, the factors mean nothing
  blendColorSrcFactor: 'one',
  blendColorDstFactor: 'one-minus-src-alpha',
  blendAlphaOperation: 'add',
  blendAlphaSrcFactor: 'one',
  blendAlphaDstFactor: 'one-minus-src-alpha',
} as const

function tileLayer(name: string, { id, about, look = {}, onTrouble }: Tiles, maxZoom: number): Layer {
  const { width, height, tile, levels } = about
  return new TileLayer<ImageBitmap | null>({
    id: `${name} ${width} ${height}`, // another image of the same size takes over the place, so there is no gap between them
    extent: [0, 0, width, height],
    tileSize: tile,
    minZoom: 1 - levels,
    maxZoom,
    maxRequests: 8,
    debounceTime: 40, // milliseconds. Tiles that are only passed on the way aren't asked for
    zoomOffset: devicePixelRatio >= 1.5 ? 1 : 0,
    updateTriggers: { getTileData: [id, look.channel, look.low, look.high, look.hide] },
    getTileData: async ({ index: { x, y, z }, signal }) => tileOf(id, -z, x, y, look, signal),
    onTileError: (problem) => problem?.name !== 'AbortError' && onTrouble(problem),
    renderSubLayers: ({ data, tile: { bbox }, id: part }) => {
      if (!data) return null
      const { left, top, right, bottom } = bbox as { left: number; top: number; right: number; bottom: number }
      const bounds: [number, number, number, number] = [left, Math.min(bottom, height), Math.min(right, width), top]
      // Close up, the pixels of the image are visible as they are.
      return new BitmapLayer({
        id: part,
        image: data,
        bounds,
        textureParameters: { minFilter: 'linear', magFilter: 'nearest' },
        parameters: MULTIPLIED,
      })
    },
  })
}

// --- objects ---

/** Four numbers per item: a colour of `Colours`, or the plain one. */
function paint(rows: ArrayLike<number>, colours: Colours | null, times: (index: number) => number, total: number) {
  const paints = new Uint8Array(4 * total)
  let at = 0
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index] ?? 0
    const [red = 0, green = 0, blue = 0] = colours ? colours.paints.subarray(3 * row, 3 * row + 3) : PLAIN
    for (let end = at + times(index); at < end; at += 1) paints.set([red, green, blue, 255], 4 * at)
  }
  return paints
}

type Line = { id: string; width: number; color?: readonly number[]; paints?: Uint8Array }

function paths({ rows, starts, points }: Outlines, { id, width, color, paints }: Line): Layer {
  return new PathLayer({
    id,
    data: {
      length: rows.length,
      startIndices: starts,
      attributes: {
        getPath: { value: points, size: 2 },
        ...(paints ? { getColor: { value: paints, size: 4, normalized: true } } : {}),
      },
    },
    _pathType: 'open', // the last point of an outline is its first one
    positionFormat: 'XY',
    widthUnits: 'pixels',
    getWidth: width,
    miterLimit: 2,
    ...(color ? { getColor: [...color] as [number, number, number, number] } : {}),
  })
}

/** Far outside of every image. Drawn from the beginning, because the graphics driver needs half a second for the first
 * line and the first point, and the page would stand still when the first objects appear. */
const FAR = -1e6
const HIDDEN: Outlines = {
  rows: Uint32Array.of(0),
  starts: Uint32Array.of(0, 2),
  points: Float32Array.of(FAR, FAR, FAR + 1, FAR),
  more: false,
}

const THICK = 1.8 // pixels
/** Lines are thinner when the objects look small, or nobody could see what is inside of them. `size` is in pixels. */
export const lineFor = (size: number): number => [0.7, 1, 1.4].find((width) => size < 11 * width) ?? THICK

/** `line` is the width in pixels. `name` is only needed if there are other things on the same image. */
export function outlineLayers(outlines: Outlines | null, colours: Colours | null, line = THICK, name = ''): Layer[] {
  const shown = outlines?.rows.length ? outlines : HIDDEN
  const { rows, starts } = shown
  const total = starts.at(-1) ?? 0
  const paints = paint(
    rows,
    shown === HIDDEN ? null : colours,
    (at) => (starts[at + 1] ?? 0) - (starts[at] ?? 0),
    total,
  )
  return [
    paths(shown, { id: `${name}edges`, width: 2 * line, color: EDGE }),
    paths(shown, { id: `${name}outlines`, width: line, paints }),
  ]
}

const FILL = 90 // of 255

/** The insides of regions, when their colours mean something. */
export function fillLayer(outlines: Outlines, { paints }: Colours, name = ''): Layer {
  return new SolidPolygonLayer<{ row: number; rings: [number, number][][] }>({
    id: `${name}insides`,
    data: polygonsOf(outlines),
    getPolygon: ({ rings }) => rings,
    getFillColor: ({ row }) => {
      const [red = 0, green = 0, blue = 0] = paints.subarray(3 * row, 3 * row + 3)
      return [red, green, blue, FILL]
    },
    positionFormat: 'XY',
  })
}

/** Radius in pixels of a dot that stands for an object of which only the place is known. */
export const DOT = 3.6

/** One dot per object, when their outlines would be too many or too small. */
export function pointLayer(
  points: Float32Array | null,
  colours: Colours | null,
  visible: (row: number) => boolean = () => true,
  radius = 2.2,
  name = '',
): Layer {
  const rows = points ? [...Array(points.length / 2).keys()].filter(visible) : []
  const places = rows.length ? new Float32Array(2 * rows.length) : Float32Array.of(FAR, FAR)
  rows.forEach((row, at) => {
    places.set([points?.[2 * row] ?? FAR, points?.[2 * row + 1] ?? FAR], 2 * at)
  })
  const length = places.length / 2
  const paints = paint(rows.length ? rows : [0], rows.length ? colours : null, () => 1, length)
  return new ScatterplotLayer({
    id: `${name}points`,
    data: {
      length,
      attributes: {
        getPosition: { value: places, size: 2 },
        getFillColor: { value: paints, size: 4, normalized: true },
      },
    },
    radiusUnits: 'pixels',
    getRadius: radius,
    stroked: true,
    lineWidthUnits: 'pixels',
    getLineWidth: 0.8,
    getLineColor: [...EDGE],
  })
}

/** Squares in place of the objects, when there are too many to see single ones. */
export function crowdLayer(density: Density, { width, height }: Size, name = ''): Layer {
  return new BitmapLayer({
    id: `${name}crowd`,
    image: crowdPicture(density),
    bounds: [0, height, width, 0],
    textureParameters: { minFilter: 'nearest', magFilter: 'nearest' },
  })
}

// --- what the user points at ---

const WHITE = [255, 255, 255, 255] as const

/** The object under the pointer or the chosen one: its outline, or a ring around its place. */
export function markLayers(name: string, outlines: Outlines | null, spot: Spot | null = null, width = 3): Layer[] {
  if (outlines?.rows.length) {
    return [
      paths(outlines, { id: `${name} edge`, width: 2 * width + 0.5, color: [0, 0, 0, 200] }),
      paths(outlines, { id: name, width, color: WHITE }),
    ]
  }
  if (!spot || Number.isNaN(spot.x)) return []
  // With names of their own: deck.gl keeps what it prepared for a name, and an outline may take over.
  const ring = (part: string, width: number, color: readonly number[]) =>
    new ScatterplotLayer<Spot>({
      id: `${name} ${part}`,
      data: [spot],
      getPosition: ({ x, y }) => [x, y],
      radiusUnits: 'pixels',
      getRadius: 8,
      filled: false,
      stroked: true,
      lineWidthUnits: 'pixels',
      getLineWidth: width,
      getLineColor: [...color] as [number, number, number, number],
    })
  return [ring('ring edge', 5.5, [0, 0, 0, 200]), ring('ring', 2.5, WHITE)]
}

export function rulerLayers(from: Spot, to: Spot): Layer[] {
  const line = (id: string, width: number, color: readonly number[]) =>
    new LineLayer<{ from: Spot; to: Spot }>({
      id,
      data: [{ from, to }],
      getSourcePosition: (each) => [each.from.x, each.from.y],
      getTargetPosition: (each) => [each.to.x, each.to.y],
      widthUnits: 'pixels',
      getWidth: width,
      getColor: [...color] as [number, number, number, number],
    })
  return [line('ruler edge', 5, [0, 0, 0, 200]), line('ruler', 2, WHITE)]
}

/** The place of the image, for objects whose image isn't there. */
export function sheetLayer({ width, height }: Size): Layer {
  const corners = Float32Array.of(0, 0, width, 0, width, height, 0, height, 0, 0)
  const outline = { rows: Uint32Array.of(0), starts: Uint32Array.of(0, 5), points: corners, more: false }
  return paths(outline, { id: 'sheet', width: 1, color: [128, 128, 128, 255] })
}
