import { describe, expect, test } from 'vitest'
import type { FoundObject, ModelCard, ModelInput } from '../api/contracts.gen'
import { GROUPS, OTHER } from '../viewer/colours'
import {
  bestWay,
  brightnessOf,
  counted,
  doubled,
  idFor,
  isBlueFirst,
  isNetwork,
  mistakesIn,
  namesIn,
  plainly,
  siteOf,
  slotsOf,
  turned,
  waysFor,
  whatCounts,
  withBrightness,
} from './card'

const INPUT: ModelInput = { width: 640, height: 640, channels: ['red', 'green', 'blue'], white: 1, mean: [], sd: [] }
const CARD: ModelCard = {
  id: 'bees',
  name: 'Bees',
  task: 'detect',
  file: { sha256: 'a', bytes: 100 },
  classes: ['bee', '', 'wasp'],
  input: INPUT,
  output: { layout: 'table', boxes: 'out' },
  looks_at: 'image',
  score: 0.4,
}

describe('how a network wants its images', () => {
  test.each(waysFor(INPUT))('the usual way "%s" is known again, also with blue first', (way) => {
    const wants = withBrightness(INPUT, way)
    expect(brightnessOf(wants)).toBe(way)
    expect(brightnessOf(turned(wants))).toBe(way)
    expect(turned(turned(wants))).toEqual(wants)
  })

  test('each channel keeps its numbers if blue comes first', () => {
    const blue = turned(INPUT)
    expect([isBlueFirst(INPUT), isBlueFirst(blue)]).toEqual([false, true])
    expect(withBrightness(blue, 'imagenet').mean).toEqual([0.406, 0.456, 0.485])
    expect(turned(withBrightness(INPUT, 'imagenet'))).toEqual(withBrightness(blue, 'imagenet'))
  })

  test('numbers that somebody has measured for their own images are none of the usual ways', () => {
    expect(brightnessOf({ ...INPUT, mean: [0.4, 0.3, 0.2], sd: [0.2, 0.2, 0.2] })).toBe('own')
    expect(brightnessOf({ ...INPUT, mean: [0.48500001, 0.456, 0.406], sd: [0.229, 0.224, 0.225] })).toBe('imagenet')
  })

  test('what a single image shows is only a guess, and the page says so', () => {
    const tried = { images: 8, found: true, changed: true, ways: [] }
    const sure =
      'Of all usual ways, this one worked best with 8 images: black and white are 0 and 1, and the colours are'
    expect(bestWay(tried, INPUT)).toBe(`${sure} red, green, blue.`)
    expect(bestWay({ ...tried, images: 1 }, INPUT)).toMatch(/with 1 image: .+ With so few images, that can be wrong/)
    expect(bestWay({ ...tried, images: 3 }, INPUT)).not.toContain('few')
  })

  test('there is no ImageNet without colours', () => {
    const grey = { ...INPUT, channels: ['grey'] }
    expect(waysFor(grey)).not.toContain('imagenet')
    expect(withBrightness(grey, 'signed').mean).toEqual([0.5])
  })
})

describe('names', () => {
  const three = { n: 3, more: false }

  test.each([
    ['bee\nfly\nwasp', ['bee', 'fly', 'wasp']],
    ['bee\nfly\nwasp\n\n', ['bee', 'fly', 'wasp']],
    [' bee \r\n\nwasp', ['bee', '', 'wasp']],
    ['bee', ['bee', '', '']],
    ['', ['', '', '']],
    ['a\nb\nc\nd', ['a', 'b', 'c', 'd']],
  ])('one on each line, and an empty one for something that is no result: %j', (text, names) => {
    expect(namesIn(text, three)).toEqual(names)
  })

  test('what is wrong is said next to its field', () => {
    const wrong = (more: Partial<ModelCard>, slots = three) =>
      mistakesIn({ ...CARD, ...more }, slots).map(({ about, name }) => [about, name])
    expect(wrong({})).toEqual([])
    expect(wrong({ name: '  ' })).toEqual([['name', undefined]])
    expect(wrong({ classes: ['', '', ''] })).toEqual([['classes', undefined]])
    expect(wrong({ classes: ['a', 'b', 'c', 'd'] })).toEqual([['classes', undefined]])
    expect(wrong({ classes: ['a', 'b', 'c', 'd'] }, { n: 3, more: true })).toEqual([])
    expect(wrong({ classes: ['bee', 'fly', 'bee'] })).toEqual([['classes', 'bee']])
    expect(wrong({ page: 'https://example.org/bees' })).toEqual([])
    expect(wrong({ page: 'http://example.org' })).toEqual([['page', undefined]])
  })

  test('a list of finished objects may hold more kinds than the file says', () => {
    expect(slotsOf(CARD)).toEqual({ n: 3, more: false })
    expect(slotsOf({ ...CARD, output: { layout: 'list' } })).toEqual({ n: 3, more: true })
  })

  test('so may a network that only gives the number of a class for each pixel', () => {
    const pixels = (finish: 'none' | 'softmax', classes = CARD.classes): ModelCard => ({
      ...CARD,
      task: 'segment',
      classes,
      output: { layout: 'pixels', finish },
    })
    expect(slotsOf(pixels('none'))).toEqual({ n: 3, more: true }) // finished scores would look the same
    expect(slotsOf(pixels('none'), false)).toEqual({ n: 3, more: false }) // but the program has seen its answers
    expect(slotsOf(pixels('softmax')).more).toBe(false)
    expect(slotsOf(pixels('none', ['leaf'])).more).toBe(false)
  })
})

test.each([
  ['Wheat heads (2026)', 'wheat-heads-2026'],
  ['  Käfer & Blätter ', 'kafer-blatter'],
  ['小麦', 'model'],
  ['Bees', 'bees-3'],
  [`${'a'.repeat(55)} b`, 'a'.repeat(55)],
])('an id for %j', (name, id) => {
  expect(idFor(name, new Set(['bees', 'bees-2']), 'model')).toBe(id)
})

test('networks of every kind go to the wizard, which says what to do with them', () => {
  expect(['Best.ONNX', 'best.pt', 'net.h5', 'a.safetensors'].every(isNetwork)).toBe(true)
  expect(['photo.png', 'model.json', 'onnx'].some(isNetwork)).toBe(false)
})

test('a new name or another score needs no new answer from the network', () => {
  const same = (more: Partial<ModelCard>) => whatCounts({ ...CARD, ...more }) === whatCounts(CARD)
  expect(same({ name: 'Wasps', score: 0.1, licence: 'MIT', classes: ['honey bee', '', 'wasp'] })).toBe(true)
  expect(same({ input: { sd: [], mean: [], ...INPUT } })).toBe(true) // the same in another order
  expect(same({ pixel_size: 0.1 })).toBe(true) // it doesn't matter for whole images
  expect(same({ classes: ['bee', 'fly', 'wasp'] })).toBe(false) // now there is a result that was left out
  expect(same({ looks_at: 'tiles' })).toBe(false)
  expect(same({ overlap: 0.5 })).toBe(false)
  expect(same({ input: turned(INPUT) })).toBe(false)
})

test('of pixels, the page has every class already', () => {
  const pixels: ModelCard = { ...CARD, task: 'segment', output: { layout: 'pixels', scores: 'out' } }
  const same = (more: Partial<ModelCard>) => whatCounts({ ...pixels, ...more }) === whatCounts(pixels)
  expect(same({ score: 0, classes: ['', 'fly', 'wasp'], overlap: 0.5 })).toBe(true)
  expect(same({ classes: ['bee', '', 'wasp', 'fly'] })).toBe(false)
  expect(same({ input: withBrightness(INPUT, 'bytes') })).toBe(false)
})

test('two cards that only want other colours look at the same thing', () => {
  const plain = whatCounts(plainly(CARD))
  for (const way of waysFor(INPUT)) {
    for (const input of [withBrightness(INPUT, way), turned(withBrightness(INPUT, way))]) {
      expect(whatCounts(plainly({ ...CARD, input }))).toBe(plain)
    }
  }
  expect(whatCounts(plainly({ ...CARD, input: { ...INPUT, fit: 'pad' } }))).not.toBe(plain)
})

describe('what counts of a trial', () => {
  const object = (name: string, score: number, box: FoundObject['box'] = [0, 0, 1, 1]): FoundObject => ({
    name,
    score,
    box,
    outline: [],
  })
  const before = ['class 1', 'class 2', 'class 3']

  test('with the names of now, and what is no result is left out', () => {
    const objects = [object('class 3', 0.9), object('class 1', 0.5), object('class 3', 0.3), object('class 2', 0.8)]
    const { shown, groups } = counted(objects, before, { ...CARD, classes: ['bee', '', 'wasp'] })
    expect(shown.map(({ name, score }) => [name, score])).toEqual([
      ['wasp', 0.9],
      ['bee', 0.5],
    ])
    expect(groups).toEqual([
      { name: 'wasp', count: 1, paint: GROUPS[0] },
      { name: 'bee', count: 1, paint: GROUPS[1] },
    ])
  })

  test('each kind keeps its colour while the user moves the lowest score', () => {
    const objects = [object('class 2', 0.9), object('class 3', 0.6), object('class 1', 0.3), object('class 2', 0.2)]
    const card = { ...CARD, classes: ['bee', 'fly', 'wasp'] }
    const paints = (score: number) => counted(objects, before, { ...card, score }).groups.map((group) => group.paint)
    expect([0.1, 0.4, 0.7, 0.95].map(paints)).toEqual([GROUPS.slice(0, 3), GROUPS.slice(0, 2), [GROUPS[0]], []])
  })

  test('kinds without a colour of their own share the last one', () => {
    const many = Array.from({ length: 12 }, (_, at) => `kind ${at}`)
    const { groups } = counted(
      many.map((name) => object(name, 0.9)),
      many,
      { ...CARD, classes: many },
    )
    expect(groups.map(({ paint }) => paint)).toEqual(many.map((_, at) => GROUPS[at] ?? OTHER))
  })

  test('two boxes around one thing are noticed', () => {
    const [one, near, far]: FoundObject['box'][] = [
      [0.1, 0.1, 0.3, 0.3],
      [0.12, 0.1, 0.32, 0.3],
      [0.28, 0.1, 0.48, 0.3],
    ] as FoundObject['box'][]
    const found = (...boxes: (FoundObject['box'] | undefined)[]) =>
      boxes.map((box, at) => object('bee', 0.9 - at / 10, box))
    expect(doubled(found(one, near, far))).toBe(1)
    expect(doubled(found(one, far))).toBe(0)
    expect(doubled([object('bee', 0.9, one), object('wasp', 0.8, near)])).toBe(0)
  })
})

test('the place that a file comes from', () => {
  expect(siteOf('https://huggingface.co/a/b.onnx')).toBe('huggingface.co')
  expect(siteOf('nonsense')).toBe('nonsense')
})
