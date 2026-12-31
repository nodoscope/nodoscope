import type { ModelCard, SeenPixels } from '../api/contracts.gen'
import { OTHER, type Paint } from '../viewer/colours'

// What a network says of every pixel. The page counts and paints it, so that a new name or limit shows at once.

export type Pixels = {
  width: number
  height: number
  /** The number of the most likely class of each pixel */
  kinds: Uint16Array
  /** Its score. 255 means 1 */
  scores: Uint8Array
}

const NO_DATA = 65535 // instead of a class

export function unpacked({ width, height, kinds, scores }: SeenPixels): Pixels {
  const bytes = (text: string) => Uint8Array.from(atob(text), (letter) => letter.charCodeAt(0))
  return { width, height, kinds: new Uint16Array(bytes(kinds).buffer), scores: bytes(scores) }
}

export type Area = { name: string; paint: Paint; share: number }

export type Areas = {
  /** Where the class of each pixel is among those with a name. -1: the pixel is nothing */
  places: Int16Array
  /** The classes that are there, the largest one first. The shares are of all pixels with data */
  areas: Area[]
  /** What is nothing */
  rest: number
  /** What would count without the lowest score */
  low: number
}

type Rules = Pick<ModelCard, 'classes' | 'score'>

/** What of an answer counts, with the names and the lowest score of now. */
export function areasOf({ kinds, scores }: Pixels, { classes, score = 0 }: Rules, colours: readonly Paint[]): Areas {
  const names = classes.filter(Boolean)
  let next = 0
  const placeOf = classes.map((name) => (name ? next++ : -1))
  const counts = names.map(() => 0)
  const places = new Int16Array(kinds.length).fill(-1)
  const lowest = 255 * score - 0.5 // the scores were rounded
  let [all, low] = [0, 0]
  for (let at = 0; at < kinds.length; at += 1) {
    const kind = kinds[at] as number
    if (kind === NO_DATA) continue
    all += 1
    const place = placeOf[kind] ?? -1
    if (place < 0) continue
    if ((scores[at] as number) < lowest) {
      low += 1
      continue
    }
    places[at] = place
    counts[place] = (counts[place] ?? 0) + 1
  }
  const areas = names
    .map((name, place) => ({ name, paint: colours[place] ?? OTHER, share: (counts[place] ?? 0) / Math.max(1, all) }))
    .filter(({ share }) => share)
    .sort((one, other) => other.share - one.share)
  const rest = all ? 1 - areas.reduce((sum, { share }) => sum + share, 0) : 0
  return { places, areas, rest, low: low / Math.max(1, all) }
}

const INSIDE = 100 // of 255, as in the viewer. An edge covers everything

/** Red, green, blue and cover of each pixel. */
export function painted(places: Int16Array, width: number, colours: readonly Paint[]): Uint8ClampedArray<ArrayBuffer> {
  const pixels = new Uint8ClampedArray(4 * places.length)
  for (let at = 0; at < places.length; at += 1) {
    const place = places[at] as number
    if (place < 0) continue
    const column = at % width
    const edge =
      (column > 0 && places[at - 1] !== place) ||
      (column < width - 1 && places[at + 1] !== place) ||
      (at >= width && places[at - width] !== place) ||
      (at < places.length - width && places[at + width] !== place)
    const [red, green, blue] = colours[place] ?? OTHER
    pixels[4 * at] = red
    pixels[4 * at + 1] = green
    pixels[4 * at + 2] = blue
    pixels[4 * at + 3] = edge ? 255 : INSIDE
  }
  return pixels
}
