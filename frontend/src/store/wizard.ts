import { create } from 'zustand'
import { ask, explain, Refused } from '../api/ask'
import type { FileEntry, ModelCard, ModelDraft, ModelInput, ModelTrial, SeenWay, TryModel } from '../api/contracts.gen'
import { inputOf } from '../graph/catalog'
import { infoOf, originOf } from '../graph/connect'
import { inOrder } from '../graph/places'
import { type Point, type Port, stepOf } from '../graph/types'
import { t } from '../i18n'
import { ENOUGH, idFor, mistakesIn, plainly, type Slots, slotsOf, whatCounts } from '../models/card'
import { addWithModel, setParam } from './actions'
import { useFlow } from './flow'
import { catalog } from './library'
import { addModel, describeModel, useModels } from './models'
import { attempt, openDialog, say, useScreen } from './screen'
import { useStatus } from './status'

// How the user brings a network of their own. Its file doesn't say everything that a model needs. So the user sees what
// the network finds in an image, and changes the description until that is right.

/** An image to try it with: a file, or what a node has made. */
export type Picture = {
  name: string
  file?: string
  artifact?: string
}

type Opening = {
  /** The input of a node that gets the model */
  to: Port | null
  /** Where the file was dropped. Without `to`, a new node appears there */
  at: Point | null
  /** The workflow brings along the description of this model, so only its file is missing */
  wanted: ModelCard | null
  /** The model is here already, and gets another description */
  again: ModelCard | null
}

export type Compared = {
  /** The question, whatever the way */
  about: string
  ways: SeenWay[]
  /** What the network has seen, and its colours, as in a trial */
  trial: ModelTrial
}

type Wizard = Opening & {
  /** The output with the images of this workflow. A new node for the model gets them, whatever it is tried with */
  from: Port | null
  /** The file is being read, or the model is being added */
  busy: 'look' | 'add' | null
  /** Why that didn't work */
  trouble: Refused | null
  /** What the file says */
  draft: ModelDraft | null
  /** What the user says. null: there is no file yet */
  card: ModelCard | null
  slots: Slots

  picture: Picture | null
  /** The name of an image that is on its way to the server */
  coming: string | null
  /** Which part of a large image */
  part: Pick<TryModel, 'part' | 'place'>
  trying: 'try' | 'search' | null
  trial: ModelTrial | null
  /** Why there is no trial */
  problem: Refused | null
  /** The question that the trial or the problem answers */
  about: string
  /** What a network for pixels said of the image in all usual ways, when the program tried them */
  compared: Compared | null
  /** What nobody knows yet: not the file, not the user, and not this program */
  open: NonNullable<ModelDraft['open']>
  /** The user wants the program to find out in which way the network should see its images */
  wish: boolean
  /** Where the program has tried to find it out by itself. Without a picture, that was enough for other ones too */
  searched: { view: string; picture: Picture | null } | null
}

const NOTHING: Wizard = {
  to: null,
  at: null,
  wanted: null,
  again: null,
  from: null,
  busy: null,
  trouble: null,
  draft: null,
  card: null,
  slots: { n: 1, more: false },
  picture: null,
  coming: null,
  part: {},
  trying: null,
  trial: null,
  problem: null,
  about: '',
  compared: null,
  open: [],
  wish: false,
  searched: null,
}

export const useWizard = create<Wizard>()(() => NOTHING)

const { getState: get, setState: set } = useWizard

/** Ends when the user chooses another file or closes the wizard. Answers that arrive later don't count. */
let session = new AbortController()
/** Ends when the user closes the wizard. */
let visit = new AbortController()
let timer: ReturnType<typeof setTimeout> | undefined

function begin(more: Partial<Wizard> = {}): AbortSignal {
  session.abort()
  session = new AbortController()
  clearTimeout(timer)
  set({ ...NOTHING, ...more })
  return session.signal
}

/** `path`: the file, if the user has chosen one already. It may still be on its way to the server. */
export function openWizard({ path, ...given }: Partial<Opening> & { path?: string | Promise<string> } = {}) {
  const { again, to = null } = given
  const outputs = imagesFor(to)
  visit.abort()
  visit = new AbortController()
  begin({ ...given, from: outputs[0] ?? null, picture: outputs.map(resultOf).find((found) => !!found) ?? null })
  if (!get().picture) void firstFile(outputs, visit.signal)
  if (again) set({ card: again, slots: slotsOf(again) })
  openDialog({ name: 'wizard' })
  if (path) void chooseFile(path)
  else void work()
}

useScreen.subscribe((now, old) => {
  if (old.dialog?.name !== 'wizard' || now.dialog?.name === 'wizard') return
  visit.abort()
  begin()
})

// --- its file ---

export async function chooseFile(path: string | Promise<string>) {
  const { to, at, wanted, from, picture } = get()
  const signal = begin({ to, at, wanted, from, picture, busy: 'look' })
  try {
    const cards = Object.values(useFlow.getState().graph.requires.models ?? {})
    const draft = await ask<ModelDraft>('/api/model/look', { body: { path: await path, cards }, signal })
    if (signal.aborted) return
    const { card, open = [] } = draft
    if (!wanted) {
      set({ draft, card, slots: slotsOf(card, draft.more), open, busy: null })
      void work()
      return
    }
    if (card.file.sha256 !== wanted.file.sha256) throw otherFile(wanted)
    await add(wanted, draft.path, signal)
  } catch (problem) {
    if (!signal.aborted) set({ busy: null, trouble: explain(problem) })
  }
}

const otherFile = ({ name }: ModelCard) =>
  new Refused({ message: t('wizard.wrong', { name }), hint: t('wizard.wrong.hint'), code: 'wrong_file' })

/** Back to the choice of a file. */
export function anotherFile() {
  const { to, at, wanted, from, picture } = get()
  begin({ to, at, wanted, from, picture })
}

// --- what the user says about it ---

const PAUSE = 250 // milliseconds without a change, before the network is asked again

export function changeCard(more: Partial<ModelCard>) {
  const { card, open } = get()
  if (!card) return
  const chosen = more.input && lightOf(more.input) !== lightOf(card.input)
  const decided = [chosen && 'input', more.looks_at && 'looks_at']
  set({ card: { ...card, ...more }, open: open.filter((each) => !decided.includes(each)) })
  clearTimeout(timer)
  timer = setTimeout(() => void work(), PAUSE)
}

/** What the program can find out by trying. */
const LIGHT = ['white', 'mean', 'sd', 'channels'] as const
const lightOf = (input: ModelInput): string => JSON.stringify(LIGHT.map((name) => input[name]))

export function choosePicture(picture: Picture) {
  set({ picture, part: {} })
  void work()
}

/** One that was dropped on the page. */
export async function bringPicture(name: string, path: Promise<string>) {
  const { signal } = session
  set({ coming: name })
  const file = await attempt(() => path)
  if (signal.aborted || get().coming !== name) return
  set({ coming: null })
  if (file) choosePicture({ name, file })
}

/** Shows something else of a large image: the part around a place, or one that is far away from this one. */
export function lookAt(place?: [number, number]) {
  const { part, trial } = get()
  const last = trial?.part?.number ?? part.part ?? 0
  set({ part: place ? { part: last, place } : { part: last + 1 } })
  void work()
}

export function findWay() {
  set({ wish: true })
  void work()
}

export function tryAgain() {
  set({ about: '' })
  void work()
}

// --- what the network says ---

type Question = { card: ModelCard; picture: Picture; part: Wizard['part']; search: boolean }

/** Changes with everything that changes the answer. */
function keyOf(card: ModelCard, { file, artifact }: Picture, part: Wizard['part']): string {
  return JSON.stringify([whatCounts(card), file, artifact, card.looks_at === 'tiles' ? part : null])
}

/** What the network sees of an image. What it finds there with the wrong pixels says little about its colours. */
const viewOf = ({ looks_at, pixel_size, output }: ModelCard): string => JSON.stringify([looks_at, pixel_size, output])

/** Is there an answer to what the user has chosen now? */
export const isAnswered = ({ card, picture, part, about }: Wizard): boolean =>
  !!card && !!picture && keyOf(card, picture, part) === about

/** Small pictures of what the network says in all usual ways, if they still show what the user sees now. */
export function waysToCompare({ card, picture, part, compared }: Wizard): Compared | null {
  return card && picture && compared?.about === keyOf(plainly(card), picture, part) ? compared : null
}

/** Takes one of these ways. */
export function chooseWay({ white, mean, sd, channels }: ModelInput) {
  const { card } = get()
  if (card) changeCard({ input: { ...card.input, white, mean, sd, channels } })
}

/** What to ask the network next, or null. */
function question(): Question | null {
  const now = get()
  const { card, slots, picture, part, trial, open, wish, searched } = now
  if (!card || !picture || mistakesIn(card, slots).some(({ about }) => about === 'classes')) return null
  // The user should see something soon. To find out how the network wants its images takes longer.
  const answered = isAnswered(now)
  const known = searched?.view === viewOf(card) && (!searched.picture || searched.picture === picture)
  const search = wish || (answered && !!trial && open.includes('input') && !known)
  return search || !answered ? { card, picture, part, search } : null
}

/** The question that the network works on */
let asked: { about: string; stop: AbortController } | null = null

/** One question at a time, because each one keeps the whole computer busy. In the end, it has asked the latest one. */
async function work() {
  clearTimeout(timer)
  if (!asked) {
    for (let next = question(); next; next = question()) await put(next)
    return
  }
  // If the user has gone on, nobody waits for that answer any more.
  const next = question()
  if (next && keyOf(next.card, next.picture, next.part) !== asked.about) asked.stop.abort()
}

async function put({ card, picture, part, search }: Question) {
  const stop = new AbortController()
  const signal = AbortSignal.any([session.signal, stop.signal])
  asked = { about: keyOf(card, picture, part), stop }
  const { file = null, artifact = null } = picture
  const sent = { ...card, name: card.name.trim() || card.id, page: '' } // these may not be finished yet
  const { draft, open } = get()
  const which = { ...part, map_in_parts: open.includes('looks_at') }
  const body: TryModel = { card: sent, path: draft?.path ?? null, file, artifact, ...which, search }
  let [answered, sure] = [card, false]
  set({ trying: search ? 'search' : 'try' })
  try {
    const trial = await ask<ModelTrial>('/api/model/try', { body, signal })
    if (signal.aborted) return
    answered = taught(card, trial.card)
    set({ trial, problem: null, about: keyOf(answered, picture, part) })
    const ways = trial.tried?.ways ?? []
    if (ways.length) set({ compared: { about: keyOf(plainly(answered), picture, part), ways, trial } })
    learn(card, answered)
    sure = !!trial.tried?.found && trial.tried.images >= ENOUGH
  } catch (problem) {
    if (signal.aborted) return
    set({ trial: null, problem: explain(problem), about: keyOf(card, picture, part) })
  } finally {
    asked = null
    set({ trying: null })
  }
  if (search) set({ wish: false, searched: { view: viewOf(answered), picture: sure ? null : picture } })
}

/** With what a trial has shown: the light, whether to look at parts, and classes of which nobody has heard before. */
function taught(card: ModelCard, { input, classes, looks_at }: ModelCard): ModelCard {
  const { white, mean, sd, channels } = input
  const names = [...card.classes, ...classes.slice(card.classes.length)]
  return { ...card, looks_at, input: { ...card.input, white, mean, sd, channels }, classes: names }
}

/** Takes that over, unless the user has said something else in the meantime. */
function learn(asked: ModelCard, better: ModelCard) {
  const { card, slots } = get()
  if (!card) return
  const { white, mean, sd, channels } = better.input
  const light = lightOf(card.input) === lightOf(asked.input) && { white, mean, sd, channels }
  const looks_at = card.looks_at === asked.looks_at ? better.looks_at : card.looks_at
  const more = better.classes.slice(Math.max(asked.classes.length, card.classes.length))
  set({
    card: { ...card, looks_at, input: { ...card.input, ...light }, classes: [...card.classes, ...more] },
    slots: more.length ? { ...slots, n: better.classes.length } : slots,
  })
}

// --- the image to begin with ---

/** What the model will probably be used for: the images that go into its node, and then all others in the workflow. */
function imagesFor(to: Port | null): Port[] {
  const { graph } = useFlow.getState()
  const ids = inOrder(graph.nodes).map(({ id }) => id)
  const inputs = (id: string) => infoOf(catalog(), graph, id)?.inputs ?? []
  const outputs = (id: string) => infoOf(catalog(), graph, id)?.outputs ?? []
  const using = ids.filter((id) => inputs(id).some(({ models }) => models.length))
  const into = [...(to ? [to.node] : []), ...using].flatMap((id) =>
    inputs(id)
      .filter(({ type }) => type === 'Image')
      .map(({ name }) => originOf(catalog(), graph, { node: id, port: name })),
  )
  const others = ids.flatMap((id) =>
    outputs(id)
      .filter(({ type }) => type === 'Image')
      .map(({ name }): Port => ({ node: id, port: name })),
  )
  return [...into, ...others].filter((from) => from !== null)
}

function resultOf({ node, port }: Port): Picture | null {
  const item = useStatus.getState().shown[node]?.outputs[port]?.[0]
  return item ? { name: item.key, artifact: item.id } : null
}

/** If nothing has run yet, the files are there all the same. Which ones a folder or a pattern means, the server knows. */
async function firstFile(outputs: Port[], signal: AbortSignal) {
  const { graph, folder } = useFlow.getState()
  for (const { node } of outputs) {
    const port = infoOf(catalog(), graph, node)?.inputs.find(({ picker }) => picker)
    const given = stepOf(graph, node)?.data.params[port?.name ?? '']
    const of = Array.isArray(given) ? given[0] : given
    if (typeof of !== 'string') continue
    const query = { of, folder, endings: port?.picker?.endings.join() }
    const file = await ask<FileEntry | null>('/api/files/first', { query, signal }).catch(() => null)
    if (signal.aborted || get().picture || get().coming) return
    if (file) {
      choosePicture({ name: file.name, file: file.path })
      return
    }
  }
}

// --- the end ---

export async function finish() {
  const { card, draft, again, slots } = get()
  if (!card || mistakesIn(card, slots).length) return
  const { signal } = session
  const named = { ...card, name: card.name.trim() }
  set({ busy: 'add', trouble: null })
  try {
    if (again) {
      await describeModel(named)
      if (!signal.aborted) openDialog({ name: 'models', chosen: named.id })
    } else if (draft) await add(named, draft.path, signal)
  } catch (problem) {
    if (!signal.aborted) set({ busy: null, trouble: explain(problem) })
  }
}

/** Copies the file, unless it is here already, and gives the model to a node. */
async function add(card: ModelCard, path: string, signal: AbortSignal) {
  const { draft } = get()
  const all = useModels.getState().all ?? {}
  const old = all[card.id]
  const same = old?.card.file.sha256 === card.file.sha256
  const renamed = draft && !draft.known && card.name !== draft.card.name
  const id = renamed || (old && !same) ? idFor(card.name, new Set(Object.keys(all)), card.id) : card.id
  if (!same || old.state !== 'here') await addModel({ ...card, id }, path)
  // Whoever has closed the wizard in the meantime wants nothing more from it. The model is there all the same.
  if (!signal.aborted) give({ ...card, id })
}

function give(card: ModelCard) {
  const { to, at, from, wanted } = get()
  const { graph } = useFlow.getState()
  const suits = to && inputOf(infoOf(catalog(), graph, to.node), to.port)?.models.includes(card.task)
  if (to && suits) setParam(to.node, to.port, card.id)
  const done = suits || (wanted && !to) || (!to && at && addWithModel(card, at, from))
  // Otherwise nobody uses it yet, and the list shows that it is there.
  openDialog(done ? null : { name: 'models', chosen: card.id })
  if (done) say('good', t('wizard.added', { name: card.name }))
}
