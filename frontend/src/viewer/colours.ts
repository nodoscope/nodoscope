import type { Column, JsonValue } from '../api/contracts.gen'
import type { Density } from './shapes'

// Colours on top of an image. They are those of the node Draw objects (by Okabe and Ito), so that the viewer and a saved
// picture look alike. The image below can have any colour, so every line gets a dark edge as well.

export type Paint = readonly [number, number, number]

const YELLOW: Paint = [240, 228, 66]
const BLUE: Paint = [86, 180, 233]
const ORANGE: Paint = [230, 159, 0]
const GREEN: Paint = [0, 158, 115]
const PINK: Paint = [204, 121, 167]
const RED: Paint = [213, 94, 0]
const WHITE: Paint = [255, 255, 255]
/** For everything after the last of the groups */
export const OTHER: Paint = [150, 150, 150]

/** For objects without groups. */
export const PLAIN = YELLOW

export const GROUPS = [YELLOW, BLUE, ORANGE, GREEN, PINK, RED, WHITE]
/** From the node Compare with ground truth. */
const RESULTS = new Map<string, Paint>([
  ['matched', BLUE],
  ['missed', YELLOW],
  ['extra', RED],
  ['not checked', WHITE],
])
/** Low to high: one hue from light to dark. Checked for order, distance and against black. */
const RAMP: Paint[] = [
  [255, 235, 202],
  [252, 193, 124],
  [240, 144, 49],
  [205, 100, 24],
  [157, 70, 22],
]

export type Group = { name: string; paint: Paint; count: number }

export type Colours = {
  /** Red, green and blue of every row, one after the other */
  paints: Uint8Array
  /** For words: their colours, and which one each row has */
  groups?: Group[]
  groupOf?: Uint8Array
  /** For numbers: what the lightest and the darkest colour stand for */
  range?: { low: number; high: number }
}

/** The column that gives the colours if the user hasn't chosen one. */
export const usualColumn = (columns: Column[]): string =>
  ['result', 'class'].find((name) => columns.some((column) => column.name === name)) ?? ''

export const canColour = ({ name, kind }: Column): boolean => kind !== 'shape' && name !== 'object'

export function coloursOf(values: JsonValue[], numbers: boolean): Colours {
  return numbers ? byNumber(values.map((value) => (typeof value === 'number' ? value : Number.NaN))) : byWord(values)
}

function byWord(values: JsonValue[]): Colours {
  const words = values.map((value) => (value === null ? '' : String(value)))
  const names = [...new Set(words)].sort()
  const results = names.length > 0 && names.every((name) => RESULTS.has(name))
  // All results are listed, because it matters too that nothing was missed.
  const checked = results && names.join() !== 'not checked'
  const shown = checked ? [...RESULTS.keys()].filter((name) => name !== 'not checked' || names.includes(name)) : names
  const all = shown.slice(0, 254)
  const place = new Map(all.map((name, index) => [name, index]))
  const groups = all.map((name, index) => ({
    name,
    paint: (results ? RESULTS.get(name) : GROUPS[index]) ?? OTHER,
    count: 0,
  }))
  const [paints, groupOf] = [new Uint8Array(3 * words.length), new Uint8Array(words.length)]
  words.forEach((word, row) => {
    const at = place.get(word) ?? all.length - 1
    const group = groups[at]
    if (!group) return
    group.count += 1
    groupOf[row] = at
    paints.set(group.paint, 3 * row)
  })
  return { paints, groups, groupOf }
}

/** One object that is much larger than all others mustn't take all the colours for itself. */
const IGNORED = 0.01

function byNumber(values: number[]): Colours {
  const known = values.filter(Number.isFinite).sort((a, b) => a - b)
  const at = (share: number) => known[Math.round(share * (known.length - 1))] ?? 0
  const [low, high] = [at(IGNORED), at(1 - IGNORED)]
  const paints = new Uint8Array(3 * values.length)
  values.forEach((value, row) => {
    paints.set(Number.isFinite(value) ? onRamp(high > low ? (value - low) / (high - low) : 0.5) : OTHER, 3 * row)
  })
  return { paints, range: { low, high } }
}

/** A colour between the steps. 0 is the lowest value and 1 the highest. */
export function onRamp(share: number): Paint {
  const place = Math.min(1, Math.max(0, share)) * (RAMP.length - 1)
  const [below, above] = [RAMP[Math.floor(place)] ?? OTHER, RAMP[Math.ceil(place)] ?? OTHER]
  const mix = (channel: 0 | 1 | 2) => Math.round(below[channel] + (place % 1) * (above[channel] - below[channel]))
  return [mix(0), mix(1), mix(2)]
}

/** For squares with many objects: stronger where more of them are, and never so strong that it hides the image. */
const CROWD: Paint = [240, 144, 49]
const [FEW, MANY] = [0.08, 0.55]

export function crowdPicture({ columns, rows, counts, most }: Density): ImageData {
  const pixels = new Uint8ClampedArray(4 * counts.length)
  counts.forEach((count, at) => {
    if (count) pixels.set([...CROWD, 255 * (FEW + ((MANY - FEW) * count) / most)], 4 * at)
  })
  return new ImageData(pixels, columns, rows)
}

export const CROWD_CSS = `linear-gradient(to right, ${[FEW, MANY].map((cover) => `rgb(${CROWD.join(' ')} / ${cover})`)})`

export const css = ([red, green, blue]: Paint): string => `rgb(${red} ${green} ${blue})`
export const RAMP_CSS = `linear-gradient(to right, ${RAMP.map(css).join(', ')})`
