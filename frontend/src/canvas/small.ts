import { outlinesOf, pointsOf } from '../api/artifacts'
import type { Rows } from '../api/contracts.gen'
import type { Outlines } from '../api/shapes'
import { type Colours, crowdPicture, css, PLAIN, usualColumn } from '../viewer/colours'
import { coloursFor, isCrowd } from '../viewer/found'
import type { Size } from '../viewer/place'
import { densityOf } from '../viewer/shapes'

// All objects of an image in the small picture of a node, in the same colours as in the viewer. This draws without the
// graphics chip, because browsers allow only a few pictures that use it.

const OUTLINES = 3000 // more would become one area
const DOTS = [2.4, 6] as const // pixels, from small to large
const SQUARE = 16

type Draw = (context: CanvasRenderingContext2D) => void

/** Loads what is needed and returns what draws it. `scale`: pixels of the canvas for one of the image. */
export async function objectsOn(id: string, { count, columns }: Rows, size: Size, scale: number): Promise<Draw> {
  const column = columns.find(({ name }) => name === usualColumn(columns))
  const colours = column ? await coloursFor(id, column) : null
  if (count <= OUTLINES) {
    const outlines = await outlinesOf(id, { limit: OUTLINES })
    if (outlines.rows.length) return (context) => drawOutlines(context, outlines, colours, scale)
  }
  const points = await pointsOf(id)
  if (!isCrowd(count, size, scale)) {
    const apart = Math.sqrt((size.width * size.height) / count) * scale
    const dot = Math.min(DOTS[1], Math.max(DOTS[0], apart / 4))
    return (context) => drawDots(context, points, colours, scale, dot)
  }
  const picture = crowdPicture(densityOf(points, size, SQUARE / scale))
  return (context) => drawPicture(context, picture)
}

const paintOf = (colours: Colours | null, row: number): string => {
  const [red = 0, green = 0, blue = 0] = colours ? colours.paints.subarray(3 * row, 3 * row + 3) : PLAIN
  return css([red, green, blue])
}

function drawOutlines(
  context: CanvasRenderingContext2D,
  { rows, starts, points }: Outlines,
  colours: Colours | null,
  scale: number,
) {
  const lines = new Map<string, Path2D>()
  rows.forEach((row, ring) => {
    const paint = paintOf(colours, row)
    const line = lines.get(paint) ?? new Path2D()
    lines.set(paint, line)
    for (let at = starts[ring] ?? 0; at < (starts[ring + 1] ?? 0); at += 1) {
      const [x, y] = [(points[2 * at] ?? 0) * scale, (points[2 * at + 1] ?? 0) * scale]
      if (at === starts[ring]) line.moveTo(x, y)
      else line.lineTo(x, y)
    }
  })
  context.lineWidth = 1.8
  for (const [paint, line] of lines) {
    context.strokeStyle = paint
    context.stroke(line)
  }
}

function drawDots(
  context: CanvasRenderingContext2D,
  points: Float32Array,
  colours: Colours | null,
  scale: number,
  dot: number,
) {
  for (let row = 0; 2 * row < points.length; row += 1) {
    context.fillStyle = paintOf(colours, row)
    const [x, y] = [(points[2 * row] ?? Number.NaN) * scale, (points[2 * row + 1] ?? Number.NaN) * scale]
    context.fillRect(x - dot / 2, y - dot / 2, dot, dot) // a row without a place is NaN, which draws nothing
  }
}

function drawPicture(context: CanvasRenderingContext2D, picture: ImageData) {
  const small = new OffscreenCanvas(picture.width, picture.height)
  small.getContext('2d')?.putImageData(picture, 0, 0)
  context.imageSmoothingEnabled = false
  context.drawImage(small, 0, 0, context.canvas.width, context.canvas.height)
}
