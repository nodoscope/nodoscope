// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type { AddModel, FileEntry, ModelCard, ModelDraft, ModelInfo, ModelTrial, TryModel } from '../api/contracts.gen'
import { toWorkflow } from '../graph/convert'
import { setParam } from '../graph/edit'
import { CATALOG, graphOf, INFOS } from '../graph/testing'
import { EMPTY, type Graph, stepOf } from '../graph/types'
import { turned, withBrightness } from '../models/card'
import { useFlow } from './flow'
import { useLibrary } from './library'
import { useModels } from './models'
import { openDialog, useScreen } from './screen'
import { useStatus } from './status'
import {
  anotherFile,
  bringPicture,
  changeCard,
  chooseFile,
  choosePicture,
  chooseWay,
  findWay,
  finish,
  isAnswered,
  lookAt,
  openWizard,
  tryAgain,
  useWizard,
  waysToCompare,
} from './wizard'

// The server is a function here. It looks at files and tries networks at once, unless the test holds an answer back.

const CARD: ModelCard = {
  id: 'best',
  name: 'best',
  task: 'detect',
  file: { sha256: 'a', bytes: 100 },
  classes: ['class 1', 'class 2'],
  input: { width: 640, height: 640, channels: ['red', 'green', 'blue'], white: 1, mean: [], sd: [] },
  output: { layout: 'table', boxes: 'out' },
  looks_at: 'image',
  score: 0.4,
  overlap: 0.5,
}
const FILE = '/home/me/runs/best.onnx'
const BYTES = withBrightness(CARD.input, 'bytes')

const draft = (more: Partial<ModelDraft> = {}): ModelDraft => ({
  path: FILE,
  card: CARD,
  known: false,
  open: ['input', 'looks_at'],
  more: false,
  maker: '',
  inputs: [],
  outputs: [],
  ...more,
})
const trial = (card: ModelCard, more: Partial<ModelTrial> = {}): ModelTrial => ({
  card,
  picture: 'data:,',
  ratio: 1,
  width: 800,
  height: 600,
  part: null,
  seconds: 0.1,
  objects: [],
  pixels: null,
  colours: [],
  said: [],
  tried: null,
  ...more,
})
const searched = (images = 8, found = true) => ({ images, found, changed: found, ways: [] })
/** What the network says if it wants numbers up to 255. */
const wantsBytes =
  (images = 8) =>
  (body: TryModel) =>
    body.search ? trial({ ...body.card, input: BYTES }, { tried: searched(images) }) : trial(body.card)
const info = (card: ModelCard, state: ModelInfo['state'] = 'here'): ModelInfo => ({
  card,
  own: true,
  state,
  done: 0,
  message: '',
  fits: null,
})
const refused = (message: string, code = 'bad_file') => Response.json({ message, hint: '', code }, { status: 422 })

type Answer = object | Response
let look: (path: string) => Answer
let network: (body: TryModel) => Answer
let tries: TryModel[]
let stopped: number // questions that nobody waited for any more
let added: AddModel[]
let described: ModelCard[]
let held: (() => void)[] | null
let first: FileEntry | null
let files: Record<string, string>[] // whose first one the page wants to know

function serve(
  address: string,
  { method, body, signal }: { method?: string; body?: string; signal?: AbortSignal } = {},
) {
  const [url = '', query] = address.split('?')
  const sent = body ? JSON.parse(body) : null
  const reply = (): Answer | null => {
    if (url === '/api/files/first') return first
    if (url === '/api/model/look') return look(sent.path)
    if (url === '/api/model/try') return network(sent)
    if (url.startsWith('/api/models')) return info(method === 'PUT' ? sent : sent.card)
    return refused(`no ${url}`, 'gone')
  }
  if (url === '/api/files/first') files.push(Object.fromEntries(new URLSearchParams(query)))
  if (url === '/api/model/try') tries.push(sent)
  if (url === '/api/models') added.push(sent)
  if (method === 'PUT') described.push(sent)
  return new Promise<Response>((arrive, fail) => {
    signal?.addEventListener('abort', () => {
      stopped += 1
      fail(signal.reason)
    })
    const send = () => {
      const found = reply()
      arrive(found instanceof Response ? found : Response.json(found))
    }
    if (held) held.push(send)
    else send()
  })
}

/** Everything that happens within this time, and the answers to it. */
const wait = (ms = 0) => vi.advanceTimersByTimeAsync(ms)
const state = useWizard.getState
const searches = () => tries.map(({ search }) => search)
const open = (graph: Graph) => useFlow.getState().open({ workflow: toWorkflow(graph), path: null, folder: null })
const paramsOf = (id: string) => stepOf(useFlow.getState().graph, id)?.data.params
const PHOTO = { name: 'a.jpg', file: '/photos/a.jpg' }

/** The wizard with a file and a photo, as soon as the first answers are there. */
async function begin(picture = PHOTO) {
  openWizard({ path: FILE })
  await wait()
  choosePicture(picture)
  await wait()
}

beforeEach(() => {
  vi.useFakeTimers()
  look = () => draft()
  network = (body) => trial(body.card, { tried: body.search ? searched() : null })
  ;[tries, added, described, stopped, held, first, files] = [[], [], [], 0, null, null, []]
  vi.stubGlobal('fetch', serve)
  useLibrary.setState({ catalog: CATALOG, ready: true })
  useStatus.setState(useStatus.getInitialState(), true)
  useScreen.setState(useScreen.getInitialState(), true)
  useModels.setState({ all: {} })
  open(EMPTY)
})
afterEach(() => {
  openDialog(null)
  vi.useRealTimers()
})

describe('finding out how a network wants its images', () => {
  test('first the user sees something, then the program searches, and what it finds is the answer', async () => {
    network = wantsBytes()
    await begin()
    expect(searches()).toEqual([false, true])
    expect(state().card?.input).toEqual(BYTES)
    expect(state().trial?.tried?.images).toBe(8)
    expect(isAnswered(state())).toBe(true)
    // It counts for every photo, because so many have agreed.
    choosePicture({ name: 'b.jpg', file: '/photos/b.jpg' })
    await wait(1000)
    expect(searches()).toEqual([false, true, false])
    expect(tries.at(-1)?.card.input.white).toBe(255)
  })

  test('one image is not enough to be sure, so the next one is searched too', async () => {
    network = wantsBytes(1)
    await begin()
    choosePicture({ name: 'b.jpg', file: '/photos/b.jpg' })
    await wait(1000)
    expect(searches()).toEqual([false, true, false, true])
    choosePicture({ ...PHOTO })
    await wait(1000)
    expect(searches().slice(4)).toEqual([false, true])
  })

  test('a file that says it itself needs no search, unless the user asks for one', async () => {
    look = () => draft({ open: [] })
    await begin()
    expect(searches()).toEqual([false])
    findWay()
    await wait()
    expect(searches()).toEqual([false, true])
    expect(state().wish).toBe(false)
  })

  test('what the user has chosen stays, and nobody waits for the search any more', async () => {
    network = wantsBytes()
    held = []
    openWizard({ path: FILE })
    await wait()
    held.shift()?.()
    await wait()
    choosePicture(PHOTO)
    held.shift()?.()
    await wait()
    expect(state().trying).toBe('search')
    changeCard({ input: withBrightness(CARD.input, 'signed') })
    await wait(1000)
    expect(stopped).toBe(1)
    expect(searches()).toEqual([false, true, false])
    held.pop()?.()
    await wait(1000)
    expect(state().card?.input.mean).toEqual([0.5, 0.5, 0.5])
    expect([state().trying, tries.length]).toEqual([null, 3])
  })

  test('an answer from just before a change teaches only what the user has left open', async () => {
    held = []
    openWizard({ path: FILE })
    await wait()
    held.shift()?.()
    await wait()
    network = (body) => trial({ ...body.card, looks_at: 'tiles', input: BYTES })
    choosePicture(PHOTO)
    changeCard({ input: turned(CARD.input) })
    await wait(100)
    held.shift()?.()
    await wait()
    expect(state().card).toMatchObject({ looks_at: 'tiles', input: turned(CARD.input) })
    await wait(1000) // the next question is about blue first
    changeCard({ looks_at: 'image' })
    await wait(100)
    held.shift()?.()
    await wait()
    expect(state().card).toMatchObject({ looks_at: 'image', input: BYTES })
  })

  test('with other pixels it searches again, because the network sees something else', async () => {
    network = wantsBytes()
    await begin()
    changeCard({ looks_at: 'tiles' })
    await wait(1000)
    changeCard({ pixel_size: 0.1 })
    await wait(1000)
    expect(searches()).toEqual([false, true, false, true, false, true])
    expect(tries.at(-1)?.card.pixel_size).toBe(0.1)
  })

  test('a name, a licence and the lowest score change nothing for the network', async () => {
    await begin()
    changeCard({ name: 'Bees', licence: 'MIT', score: 0.2 })
    changeCard({ classes: ['bee', 'wasp'] })
    await wait(1000)
    expect(tries).toHaveLength(2)
    // A class that is no result is left out before boxes are compared, so this one does.
    changeCard({ classes: ['bee', ''] })
    await wait(1000)
    expect(tries).toHaveLength(3)
  })

  test('somebody who changes how an image is fitted in has said nothing about its colours', async () => {
    network = wantsBytes()
    openWizard({ path: FILE })
    await wait()
    changeCard({ input: { ...CARD.input, fit: 'pad' } })
    choosePicture(PHOTO)
    await wait(1000)
    expect(searches()).toEqual([false, true])
    expect(state().card?.input).toEqual({ ...BYTES, fit: 'pad' })
  })

  test('nobody is asked with names that can not be right', async () => {
    await begin()
    changeCard({ classes: ['bee', 'bee'] })
    await wait(1000)
    changeCard({ classes: ['', ''] })
    await wait(1000)
    expect(tries).toHaveLength(2)
  })

  test('while the user types, it waits for the end', async () => {
    await begin()
    for (const overlap of [0.6, 0.65, 0.7]) {
      changeCard({ overlap })
      await wait(100)
    }
    await wait(1000)
    expect(tries.slice(2).map(({ card }) => card.overlap)).toEqual([0.7])
  })
})

describe('comparing all ways for a network that says of every pixel what it is', () => {
  const PIXELS: ModelCard = {
    ...CARD,
    task: 'segment',
    classes: ['', 'crop', 'weed'],
    output: { layout: 'pixels', scores: 'out', finish: 'softmax' },
    score: 0,
  }
  const small = { width: 1, height: 1, kinds: 'AAA=', scores: 'AA==' }
  const both = (['share', 'signed'] as const).map((way) => ({ input: withBrightness(CARD.input, way), pixels: small }))
  const comparing = () => waysToCompare(state())?.ways.map(({ input }) => input.mean?.[0] ?? 0)

  beforeEach(() => {
    look = () => draft({ card: PIXELS })
    network = (body) => trial(body.card, { pixels: small, tried: body.search ? { ...searched(), ways: both } : null })
  })

  test('is possible after a search, and choosing one asks the network again', async () => {
    openWizard({ path: FILE })
    await wait()
    expect(comparing()).toBeUndefined()
    choosePicture(PHOTO)
    await wait()
    expect(searches()).toEqual([false, true])
    expect(comparing()).toEqual([0, 0.5])
    chooseWay(withBrightness(CARD.input, 'signed'))
    await wait(1000)
    expect(searches()).toEqual([false, true, false])
    expect(tries.at(-1)?.card.input.mean).toEqual([0.5, 0.5, 0.5])
    // It has been decided, and the user can still decide otherwise.
    expect(state().open).not.toContain('input')
    expect(comparing()).toEqual([0, 0.5])
  })

  test('new names and another lowest score need no answer, and the ways stay', async () => {
    await begin()
    changeCard({ classes: ['soil', 'crop', ''], score: 0.4 })
    await wait(1000)
    expect(tries).toHaveLength(2)
    expect(comparing()).toEqual([0, 0.5])
  })

  test.each<[string, () => void]>([
    ['another image', () => choosePicture({ name: 'b.jpg', file: '/photos/b.jpg' })],
    ['parts instead of the whole', () => changeCard({ looks_at: 'tiles' })],
    ['another shape', () => changeCard({ input: { ...CARD.input, fit: 'pad' } })],
  ])('they show something else after a change: %s', async (_, change) => {
    await begin()
    network = (body) => trial(body.card, { pixels: small, tried: body.search ? searched() : null })
    change()
    await wait(1000)
    expect(comparing()).toBeUndefined()
  })

  test('a network that finds objects has nothing to compare', async () => {
    look = () => draft()
    network = (body) => trial(body.card, { tried: body.search ? searched() : null })
    await begin()
    expect(comparing()).toBeUndefined()
  })

  test('more names than the first image has shown', async () => {
    look = () => draft({ card: { ...PIXELS, output: { layout: 'pixels', scores: 'out' } }, more: true })
    network = ({ card }) => trial({ ...card, classes: [...card.classes.slice(0, 3), 'class 3'] }, { pixels: small })
    await begin()
    expect(state().card?.classes).toEqual(['', 'crop', 'weed', 'class 3'])
    expect(state().slots).toEqual({ n: 4, more: true })
    changeCard({ classes: ['', 'crop', 'weed', 'stone', 'path', 'water'] })
    await wait(1000)
    expect(tries.at(-1)?.card.classes).toHaveLength(6)
  })
})

describe('what a trial teaches', () => {
  test('a map is looked at in parts, until the user decides it', async () => {
    const part = { number: 0, box: [0.4, 0.4, 0.6, 0.6] as [number, number, number, number] }
    network = (body) =>
      trial(body.map_in_parts ? { ...body.card, looks_at: 'tiles' } : body.card, {
        part: body.map_in_parts || body.card.looks_at === 'tiles' ? part : null,
        tried: body.search ? searched() : null,
      })
    await begin()
    expect(state().card?.looks_at).toBe('tiles')
    expect(searches()).toEqual([false, true])
    changeCard({ looks_at: 'image' })
    await wait(1000)
    expect(tries.at(-1)).toMatchObject({ map_in_parts: false, card: { looks_at: 'image' } })
    expect(state().card?.looks_at).toBe('image')
  })

  test('another part, one around a place, and the next one after that', async () => {
    look = () => draft({ open: [], card: { ...CARD, looks_at: 'tiles' } })
    network = (body) => {
      const number = body.place ? null : (body.part ?? 0)
      return trial(body.card, { part: { number, box: [0, 0, 0.5, 0.5] } })
    }
    await begin()
    lookAt()
    await wait()
    lookAt([0.25, 0.75])
    await wait()
    lookAt()
    await wait()
    expect(tries.map(({ part, place }) => [part, place])).toEqual([
      [undefined, undefined],
      [1, undefined],
      [1, [0.25, 0.75]],
      [2, undefined],
    ])
  })

  test('classes of which the file says nothing are added below the names that are there', async () => {
    look = () => draft({ open: ['classes'], card: { ...CARD, classes: ['class 1'], output: { layout: 'list' } } })
    network = (body) => trial({ ...body.card, classes: [...body.card.classes, 'class 2', 'class 3'].slice(0, 3) })
    openWizard({ path: FILE })
    await wait()
    changeCard({ classes: ['bee'] })
    choosePicture(PHOTO)
    await wait(1000)
    expect(state().card?.classes).toEqual(['bee', 'class 2', 'class 3'])
    expect(state().slots.n).toBe(3)
    expect(tries).toHaveLength(1)
  })

  test('if it can not be tried, the page says why, and asks again only if the user wants it', async () => {
    network = () => refused('This image has no colours.')
    await begin()
    expect(state().problem?.message).toBe('This image has no colours.')
    expect([state().trial, state().trying]).toEqual([null, null])
    await wait(5000)
    expect(tries).toHaveLength(1)
    network = wantsBytes()
    tryAgain()
    await wait()
    expect(state().problem).toBeNull()
    expect(searches()).toEqual([false, false, true])
  })
})

describe('the image to begin with', () => {
  const WIRED = graphOf(['load', 'smooth', 'detect'], [['smooth.image', 'detect_objects.image']])
  const given = (source: string | string[]): Graph => setParam(WIRED, 'load_images', INFOS.load, 'source', source)
  const shown = (id: string, name: string, artifact: string) => ({
    [id]: {
      outputs: { image: [{ key: name, id: artifact, type: 'Image' as const, name, raster: null, rows: null }] },
    },
  })

  test('is the one that goes into the node that gets the model', () => {
    open(WIRED)
    const results = { ...shown('load_images', 'a', '1'), ...shown('smooth', 'a', '2') }
    useStatus.setState({ shown: results as never })
    openWizard({ to: { node: 'detect_objects', port: 'model' } })
    expect(state().picture).toEqual({ name: 'a', artifact: '2' })
    expect(state().from).toEqual({ node: 'smooth', port: 'image' })
  })

  test('is the first of the chosen files, if nothing has run yet', async () => {
    first = { name: 'a.png', path: '/photos/a.png', bytes: 1, changed: 1 }
    open(given(['photos/*.png', 'more/b.png']))
    useFlow.setState({ folder: '/work' })
    openWizard({ path: FILE })
    await wait()
    expect(files).toEqual([{ of: 'photos/*.png', folder: '/work', endings: '.png' }])
    expect(state()).toMatchObject({ picture: { name: 'a.png', file: '/photos/a.png' }, from: { node: 'smooth' } })
    expect(tries[0]?.file).toBe('/photos/a.png')
  })

  test('is up to the user if there is none, or if they are quicker', async () => {
    open(given('empty folder'))
    openWizard({ path: FILE })
    await wait()
    expect(state().picture).toBeNull()

    first = { name: 'a.png', path: '/photos/a.png', bytes: 1, changed: 1 }
    held = []
    openWizard()
    choosePicture(PHOTO)
    held.shift()?.()
    await wait()
    expect(state().picture).toEqual(PHOTO)
    openWizard()
    openDialog(null)
    for (const send of held) send()
    await wait()
    expect(state().picture).toBeNull()
  })
})

describe('adding it', () => {
  const NODE = { node: 'detect_objects', port: 'model' }
  const forNode = () => {
    open(graphOf(['load', 'detect']))
    openWizard({ to: NODE, path: FILE })
    return wait()
  }

  test('the node that has asked for it gets it, under a name that is still free', async () => {
    useModels.setState({ all: { 'wheat-heads': info({ ...CARD, file: { sha256: 'z', bytes: 1 } }) } })
    await forNode()
    changeCard({ name: ' Wheat heads ' })
    await finish()
    expect(added).toEqual([
      { card: { ...CARD, id: 'wheat-heads-2', name: 'Wheat heads' }, path: FILE } satisfies AddModel,
    ])
    expect(paramsOf('detect_objects')).toMatchObject({ model: 'wheat-heads-2' })
    expect(useScreen.getState().dialog).toBeNull()
    expect(useScreen.getState().messages.at(-1)?.level).toBe('good')
    expect(state().card).toBeNull()
  })

  test('a file that is here already is not copied again', async () => {
    look = () => draft({ known: true })
    useModels.setState({ all: { best: info(CARD) } })
    await forNode()
    await finish()
    expect(added).toEqual([])
    expect(paramsOf('detect_objects')).toMatchObject({ model: 'best' })
  })

  test('one that has been dropped on the canvas becomes a node next to the images of the workflow', async () => {
    const graph = graphOf(['load', 'measure'], [['load_images.image', 'measure_objects.image']])
    open(graph)
    openWizard({ at: { x: 10, y: 10 }, path: FILE })
    await wait()
    choosePicture(PHOTO) // from somewhere else, only to try it
    await wait()
    await finish()
    expect(paramsOf('detect_objects')).toMatchObject({ model: 'best' })
    const { nodes, wires } = useFlow.getState().graph
    expect(wires.map(({ source, target }) => [source, target])).toContainEqual(['load_images', 'detect_objects'])
    const [load, measure, detect] = nodes.map((node) => node.position)
    expect(detect?.x).toBeGreaterThan(load?.x ?? 0)
    expect(detect?.y).toBeGreaterThan(measure?.y ?? 0) // below the node that is there already
    useFlow.getState().undo()
    expect(useFlow.getState().graph.nodes).toHaveLength(graph.nodes.length) // one step
  })

  test('a node that still waits for a model gets it, and keeps its own images', async () => {
    const graph = graphOf(['load', 'smooth', 'detect'], [['load_images.image', 'detect_objects.image']])
    open(graph)
    openWizard({ at: { x: 10, y: 10 }, path: FILE })
    await wait()
    await finish()
    expect(paramsOf('detect_objects')).toMatchObject({ model: 'best' })
    const { nodes, wires } = useFlow.getState().graph
    expect([nodes.length, wires.map(({ source }) => source)]).toEqual([3, ['load_images']])
  })

  test('a model for which there is no node yet is in the list', async () => {
    look = () => draft({ card: { ...CARD, task: 'segment' } })
    openWizard({ at: { x: 10, y: 10 }, path: FILE })
    await wait()
    await finish()
    expect(useFlow.getState().graph.nodes).toEqual([])
    expect(useScreen.getState().dialog).toEqual({ name: 'models', chosen: 'best' })
  })

  test('otherwise the list of models shows it', async () => {
    openWizard({ path: FILE })
    await wait()
    await finish()
    expect(added).toHaveLength(1)
    expect(useScreen.getState().dialog).toEqual({ name: 'models', chosen: 'best' })
  })

  test('a mistake keeps it open, and so does a server that refuses', async () => {
    await forNode()
    changeCard({ classes: ['bee', 'bee'] })
    await finish()
    expect(added).toEqual([])
    changeCard({ classes: ['bee', 'wasp'] })
    vi.stubGlobal('fetch', () => Promise.resolve(refused('The disk is full.', 'full')))
    await finish()
    expect(state()).toMatchObject({ busy: null, trouble: { message: 'The disk is full.' }, card: { name: 'best' } })
    expect(paramsOf('detect_objects')?.model).toBeUndefined()
  })

  test('closed in the meantime: the model is there, but nobody gets it', async () => {
    await forNode()
    held = []
    const done = finish()
    await wait()
    openDialog(null)
    held.shift()?.()
    await done
    expect(useModels.getState().all?.best?.state).toBe('here')
    expect(paramsOf('detect_objects')?.model).toBeUndefined()
    expect(useScreen.getState().dialog).toBeNull()
  })

  test('another description for a model that is here', async () => {
    openWizard({ again: CARD })
    await wait()
    expect(state()).toMatchObject({ card: CARD, slots: { n: 2, more: false } })
    choosePicture(PHOTO)
    await wait()
    expect(tries.at(-1)?.path).toBeNull()
    changeCard({ input: turned(CARD.input) })
    await finish()
    expect(described.map(({ input }) => input.channels?.[0])).toEqual(['blue'])
    expect(useScreen.getState().dialog).toEqual({ name: 'models', chosen: 'best' })
  })
})

describe('the file for a model that a workflow names', () => {
  const SAVED = { ...CARD, id: 'wheat', name: 'Wheat heads', score: 0.3 }

  test('is added with the description of the workflow', async () => {
    openWizard({ wanted: SAVED })
    await chooseFile(FILE)
    expect(added).toEqual([{ card: SAVED, path: FILE }])
    expect(useScreen.getState().dialog).toBeNull()
    expect(tries).toEqual([])
  })

  test('has to be the same file', async () => {
    look = () => draft({ card: { ...CARD, file: { sha256: 'b', bytes: 100 } } })
    openWizard({ wanted: SAVED })
    await chooseFile(FILE)
    expect(added).toEqual([])
    expect(state()).toMatchObject({ busy: null, card: null, wanted: SAVED, trouble: { code: 'wrong_file' } })
    look = () => draft()
    await chooseFile(FILE)
    expect(state().trouble).toBeNull()
    expect(added).toHaveLength(1)
  })
})

describe('answers that arrive late', () => {
  test('after the wizard was closed, or another file was chosen', async () => {
    held = []
    openWizard({ path: FILE })
    await wait()
    expect(state().busy).toBe('look')
    void chooseFile('/other.onnx')
    await wait()
    expect(stopped).toBe(1)
    openDialog(null)
    expect(stopped).toBe(2)
    for (const send of held) send()
    await wait()
    expect(state()).toMatchObject({ busy: null, card: null, trouble: null })
  })

  test('another file keeps the photo', async () => {
    await begin()
    anotherFile()
    expect(state()).toMatchObject({ card: null, draft: null, trial: null, picture: PHOTO })
    await chooseFile(FILE)
    await wait()
    expect(tries.at(-1)?.file).toBe(PHOTO.file)
  })

  test('a photo that is on its way when the next one is dropped', async () => {
    openWizard({ path: FILE })
    await wait()
    let arrive = (_: string) => {}
    const first = bringPicture('a.jpg', new Promise((done) => (arrive = done)))
    expect(state().coming).toBe('a.jpg')
    await bringPicture('b.jpg', Promise.resolve('/incoming/b.jpg'))
    arrive('/incoming/a.jpg')
    await first
    expect(state()).toMatchObject({ coming: null, picture: { name: 'b.jpg', file: '/incoming/b.jpg' } })
    await bringPicture('c.jpg', Promise.reject(new Error('gone')))
    expect(state()).toMatchObject({ coming: null, picture: { name: 'b.jpg' } })
    expect(useScreen.getState().messages.at(-1)?.level).toBe('bad')
  })
})
