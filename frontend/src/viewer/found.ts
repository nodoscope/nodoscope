import { keeper, outlinesOf, pointsOf, valuesOf } from '../api/artifacts'
import type { Column } from '../api/contracts.gen'
import type { Outlines } from '../api/shapes'
import { valueText } from '../i18n/units'
import { useAnswer } from '../ui/answer'
import { type Colours, coloursOf } from './colours'
import { boxAround, type Size, scaleOf, type View } from './place'
import { boxesOf } from './shapes'

// Objects as the picture needs them. A few thousand are shown with their outlines. Of more, only those in sight get one,
// and further away there is a dot for each, or squares that are darker where more objects are.

export type Detail = 'outlines' | 'dots' | 'crowd'

const ALL = 5000 // outlines that are loaded at once
const LIMIT = 12_000 // outlines in one answer
const TIGHT = 7 // pixels of the screen between two objects. With less, dots become one area

export function detailOf(count: number, image: Size, frame: Size, view: View): Detail {
  if (count <= ALL) return 'outlines'
  const scale = scaleOf(view)
  const part = (window: number, whole: number) => Math.min(1, window / scale / whole)
  if (count * part(frame.width, image.width) * part(frame.height, image.height) <= ALL) return 'outlines'
  return isCrowd(count, image, scale) ? 'crowd' : 'dots'
}

/** Are there so many objects that nobody could tell their dots apart? */
export const isCrowd = (count: number, { width, height }: Size, scale: number): boolean =>
  Math.sqrt((width * height) / count) * scale < TIGHT

/** The part of the image whose outlines are needed, or nothing if all of them are loaded at once. */
export const partOf = (count: number, frame: Size, view: View): string =>
  count <= ALL ? '' : boxAround(view, frame).join()

/** Width of the squares, in pixels of the image. It changes in steps, so they stay the same during a small movement. */
export const squareOf = (view: View): number => 2 ** Math.max(0, Math.ceil(Math.log2(10 / scaleOf(view))))

const isNumber = ({ kind }: Column) => kind === 'number' || kind === 'whole'

const colours = keeper(12, async (key) => {
  const [id, name, numbers] = JSON.parse(key) as [string, string, boolean]
  return coloursOf(await valuesOf(id, name), numbers)
})
export const coloursFor = (id: string, column: Column): Promise<Colours> =>
  colours(JSON.stringify([id, column.name, isNumber(column)]))

export type Found = {
  id: string
  points: Float32Array
  colours: Colours | null
  /** null: there are too many, or the objects are only points, as those that somebody counted by hand */
  outlines: Outlines | null
  /** Around each outline */
  boxes: Float32Array | null
  /** What each region is called, or the one that an object is in */
  names: string[] | null
}

/** All that belongs together comes at once, so that nobody sees new outlines in old colours. */
export function useFound(id: string | null, column: Column | null, detail: Detail, part: string, named = false) {
  const key = id && [id, column?.name, detail === 'outlines' ? part : 'none', named].join('|')
  return useAnswer<Found>(key, async () => {
    if (!id) throw new Error('no objects')
    const [points, paints, lines, names] = await Promise.all([
      pointsOf(id),
      column && coloursFor(id, column),
      detail === 'outlines' ? outlinesOf(id, { box: part || undefined, limit: LIMIT }) : null,
      named ? valuesOf(id, 'region') : null,
    ])
    const outlines = lines?.rows.length ? lines : null
    return {
      id,
      points,
      colours: paints,
      outlines,
      boxes: outlines && boxesOf(outlines),
      names: names?.map(valueText) ?? null,
    }
  })
}
