import type { FoundObject, ModelCard, ModelInput, WaySearch } from '../api/contracts.gen'
import { count, type TextKey, t } from '../i18n'
import { GROUPS, type Group, OTHER, type Paint } from '../viewer/colours'

// What the user says about a model, in the words of its card. Nothing here asks the server.

/** Files with trained networks. Only the first kind can be used. For the others, the program says how to change them. */
export const NETWORKS = ['.onnx', '.pt', '.pth', '.ckpt', '.h5', '.keras', '.tflite', '.safetensors']

export const isNetwork = (name: string): boolean => NETWORKS.some((ending) => name.toLowerCase().endsWith(ending))

// --- brightness and colours ---

/** What black and white become. imagenet: like in the photos that most networks have seen first. */
export type Brightness = 'share' | 'bytes' | 'signed' | 'imagenet' | 'own'

const COLOURS = ['red', 'green', 'blue']
/** The same numbers are in view/models.py. */
const MEAN = [0.485, 0.456, 0.406]
const SPREAD = [0.229, 0.224, 0.225]

export const isColoured = ({ channels = COLOURS }: ModelInput): boolean =>
  channels.length === 3 && COLOURS.every((name) => channels.includes(name))

/** The numbers for red, green and blue, in the order of these channels. */
const inOrder = (values: number[], channels: string[]) => channels.map((name) => values[COLOURS.indexOf(name)] ?? 0)

export function withBrightness(input: ModelInput, way: Exclude<Brightness, 'own'>): ModelInput {
  const { channels = COLOURS } = input
  const half = channels.map(() => 0.5)
  if (way === 'bytes') return { ...input, white: 255, mean: [], sd: [] }
  if (way === 'signed') return { ...input, white: 1, mean: half, sd: half }
  if (way === 'imagenet') return { ...input, white: 1, mean: inOrder(MEAN, channels), sd: inOrder(SPREAD, channels) }
  return { ...input, white: 1, mean: [], sd: [] }
}

export const waysFor = (input: ModelInput): Exclude<Brightness, 'own'>[] =>
  isColoured(input) ? ['share', 'bytes', 'signed', 'imagenet'] : ['share', 'bytes', 'signed']

/** Which of the usual ones it is. Files can also bring numbers of their own. */
export function brightnessOf(input: ModelInput): Brightness {
  const text = ({ white = 1, mean = [], sd = [] }: ModelInput) =>
    JSON.stringify([white, ...[mean, sd].map((values) => values.map((value) => value.toFixed(3)))])
  return waysFor(input).find((way) => text(withBrightness(input, way)) === text(input)) ?? 'own'
}

export const isBlueFirst = ({ channels = COLOURS }: ModelInput): boolean => channels[0] === 'blue'

/** Red first or blue first. The numbers for each channel go with it. */
export const turned = ({ channels = COLOURS, mean = [], sd = [], ...input }: ModelInput): ModelInput => ({
  ...input,
  channels: channels.toReversed(),
  mean: mean.toReversed(),
  sd: sd.toReversed(),
})

/** Images, or parts of one, that have to agree. With one, the right way was found in 78 % of all cases, with 8 in 99.5 %. */
export const ENOUGH = 3

/** What trying all usual ways has shown, and how much that is worth. */
export function bestWay({ images, ways }: WaySearch, input: ModelInput): string {
  const way = {
    images: count('count.images', images),
    light: t(`light.${brightnessOf(input)}`),
    order: t(isBlueFirst(input) ? 'wizard.order.blue' : 'wizard.order.red'),
  }
  return [
    t(isColoured(input) ? 'wizard.tried' : 'wizard.tried.grey', way),
    images < ENOUGH && t('wizard.tried.few'),
    !!ways.length && t('wizard.tried.pixels'),
  ]
    .filter(Boolean)
    .join(' ')
}

// --- names ---

/** How many things the network can tell apart. */
export type Slots = {
  n: number
  /** There may be more: it gives finished objects, and its file doesn't say how many kinds there are */
  more: boolean
}

/** `more`: what the file says about it. A card alone only tells whether it could be so. */
export function slotsOf({ classes, output: { layout, finish } }: ModelCard, more?: boolean): Slots {
  const numbers = layout === 'pixels' && finish === 'none' && classes.length > 1
  return { n: classes.length, more: more ?? (layout === 'list' || numbers) }
}

/** One name on each line. Somebody who has pressed Enter after the last one doesn't mean another one. */
export function namesIn(text: string, { n }: Slots): string[] {
  const names = text.split('\n').map((name) => name.trim())
  while (names.length > n && !names.at(-1)) names.pop()
  while (names.length < n) names.push('')
  return names
}

export type Mistake = { about: 'name' | 'classes' | 'page'; text: TextKey; name?: string }

/** What keeps a card from being used, as far as the user can change it. */
export function mistakesIn({ name, classes, page = '' }: ModelCard, { n, more }: Slots): Mistake[] {
  const named = classes.filter(Boolean)
  const twice = named.find((each, at) => named.indexOf(each) !== at)
  const found: (Mistake | false)[] = [
    !name.trim() && { about: 'name', text: 'mistake.unnamed' },
    !named.length && { about: 'classes', text: 'mistake.nothing' },
    !more && classes.length > n && { about: 'classes', text: 'mistake.many' },
    twice !== undefined && { about: 'classes', text: 'mistake.twice', name: twice },
    !/^(https:\/\/\S+)?$/.test(page) && { about: 'page', text: 'mistake.address' },
  ]
  return found.filter((each) => each !== false)
}

/** An id for workflows and the command line: "Wheat heads (2026)" becomes "wheat-heads-2026". */
export function idFor(name: string, taken: ReadonlySet<string>, usual: string): string {
  const plain = name
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .slice(0, 56)
    .replace(/^-+|-+$/g, '')
  const base = plain || usual
  let [id, number] = [base, 2]
  while (taken.has(id)) {
    id = `${base}-${number}`
    number += 1
  }
  return id
}

// --- trying it ---

/** Does the network say of every pixel what it is? Otherwise it finds objects. */
export const isForPixels = ({ task }: ModelCard): boolean => task === 'segment'

/** Changes with everything that changes what the network finds. Names and the lowest score don't. */
export function whatCounts(card: ModelCard): string {
  const { task, classes, input, output, looks_at, pixel_size, overlap } = card
  const sorted = (of: object) => Object.entries(of).sort(([a], [b]) => (a < b ? -1 : 1))
  const others = [sorted(input), sorted(output), looks_at, looks_at === 'tiles' ? pixel_size : null]
  // Of pixels, the page gets all classes, also those without a name.
  const names = isForPixels(card) ? [classes.length] : [classes.map(Boolean), overlap]
  return JSON.stringify([task, ...names, ...others])
}

/** The same card for a network that gets its images from 0 to 1, with red first. */
export const plainly = (card: ModelCard): ModelCard => ({
  ...card,
  input: withBrightness(isBlueFirst(card.input) ? turned(card.input) : card.input, 'share'),
})

/**
 * What of a trial counts, with the names of now, and a colour for each of them. The class with the best score gets the
 * first colour, and it keeps that when the lowest score changes.
 */
export function counted(objects: FoundObject[], before: string[], card: ModelCard) {
  const { classes, score = 0 } = card
  const groups = new Map<string, Group>()
  const shown: (FoundObject & { paint: Paint })[] = []
  for (const each of objects) {
    const name = classes[before.indexOf(each.name)] ?? each.name
    if (!name) continue
    const group = groups.get(name) ?? { name, paint: GROUPS[groups.size] ?? OTHER, count: 0 }
    groups.set(name, group)
    if (each.score < score) continue
    group.count += 1
    shown.push({ ...each, name, paint: group.paint })
  }
  return { shown, groups: [...groups.values()].filter((group) => group.count) }
}

const MUCH = 0.3 // of their joint area

/** How many of these objects share much of their area with a better one of the same kind. The best come first. */
export function doubled(objects: Pick<FoundObject, 'name' | 'box'>[]): number {
  const area = ([left, top, right, bottom]: FoundObject['box']) => Math.max(0, right - left) * Math.max(0, bottom - top)
  const shares = (one: FoundObject['box'], other: FoundObject['box']) => {
    const [left, top] = [Math.max(one[0], other[0]), Math.max(one[1], other[1])]
    const both = area([left, top, Math.min(one[2], other[2]), Math.min(one[3], other[3])])
    return both > MUCH * (area(one) + area(other) - both)
  }
  return objects.filter(({ name, box }, at) =>
    objects.slice(0, at).some((better) => better.name === name && shares(better.box, box)),
  ).length
}

// --- for people ---

/** The web site of an address, so that nobody downloads something without knowing from where. */
export function siteOf(url: string): string {
  try {
    return new URL(url).hostname
  } catch {
    return url
  }
}
