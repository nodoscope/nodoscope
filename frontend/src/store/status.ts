import { create } from 'zustand'
import { drawnWith } from '../api/artifacts'
import { ask, explain, type Refused } from '../api/ask'
import type {
  CheckResult,
  Event,
  Hello,
  ItemResult,
  ItemView,
  NodeChanged,
  NodeState,
  Problem,
  ProgramName,
  RunInfo,
  RunView,
  SampleInfo,
} from '../api/contracts.gen'
import type { Line, News } from '../api/news'
import { before } from '../graph/connect'
import { toWorkflow, withoutLooks } from '../graph/convert'
import { signatures } from '../graph/signature'
import { type Graph, isStep } from '../graph/types'
import { useFlow } from './flow'
import { catalog, useLibrary } from './library'

// The editor always shows what is true for the graph on the screen. Two sources know something about it:
//
//   check  What the cache has. Asked again after every change, so an undo makes nodes green without a run.
//   run    What happens in the latest run of this page. It counts only for nodes that haven't changed since it began,
//          which their signatures tell.

const LAST = 'nodoscope.check'
const CHECK_AFTER = 250 // milliseconds without a change
const LOOK_EVERY = 300 // milliseconds between two looks at the watched item during a run
const REMEMBER = 20 // runs of this page
const EARLY = 300 // events

type Signatures = Record<string, string>
type Lights = Record<string, NodeChanged>

type Check = {
  id: string
  at: number
  /** Of the graph that was checked */
  signatures: Signatures
  lights: Lights
  problems: Problem[]
  /** What the workflow needs and what isn't on this computer */
  samples: string[]
  models: string[]
  /** What it needs that has to run, whether it does or not */
  computers: string[]
  programs: ProgramName[]
}

type MyRun = {
  info: RunInfo
  /** Which workflow it belongs to: the number of workflows that this page had opened by then */
  opened: number
  signatures: Signatures
  lights: Lights
  /** Number of the last event */
  n: number
  /** When this page heard that it is over */
  ended: number | null
}

/** What a node made of the watched item. */
export type Shown = ItemResult & {
  /** false: from before a change */
  fresh: boolean
  /** From a run of this item alone, although the node usually takes all of them */
  partial?: string
}

type Status = {
  line: Line
  version: string | null
  /** The server was updated while the page was open */
  updated: boolean
  now: Signatures
  check: Check | null
  checking: boolean
  /** Why the check itself didn't work */
  trouble: Refused | null
  runs: RunInfo[]
  run: MyRun | null
  /** What each node says about the item that it works on */
  doing: Record<string, string>
  /** The item that the user looks at. null: the first */
  item: string | null
  /** The page is still waiting for the latest results of this item */
  asking: boolean
  /** Items that the user gave up. Nodes that need all items go on without them */
  givenUp: string[]
  shown: Record<string, Shown>
  /** For each node in `shown`: the run or the check that the results are from */
  from: Record<string, string>
  samples: Record<string, SampleInfo>
}

export const useStatus = create<Status>()(() => ({
  line: 'connecting',
  version: null,
  updated: false,
  now: {},
  check: null,
  checking: false,
  trouble: null,
  runs: [],
  run: null,
  doing: {},
  item: null,
  asking: false,
  givenUp: [],
  shown: {},
  from: {},
  samples: {},
}))

const { getState: get, setState: set } = useStatus

/** The node has finished */
export const GOOD: NodeState[] = ['done', 'cached']
const OPEN: RunInfo['state'][] = ['queued', 'running']

export const isOpen = (info: RunInfo): boolean => OPEN.includes(info.state)

// --- lights ---

/** Who knows more about this node? */
export function sourceOf({ now, check, run }: Status, id: string): 'run' | 'check' | null {
  const unchanged = run?.lights[id] && run.signatures[id] === now[id]
  if (unchanged && (run.ended === null || !check || check.at < run.ended)) return 'run'
  return check?.lights[id] ? 'check' : null
}

export function lightOf(status: Status, id: string): NodeChanged | null {
  const source = sourceOf(status, id)
  const light = (source && status[source]?.lights[id]) || null
  return light && GOOD.includes(light.state) && wasChanged(status, id) ? doubted(light) : light
}

/** Has the node changed since the last check? A newer one will come soon, but nobody should trust its results until then. */
const wasChanged = (status: Status, id: string): boolean =>
  sourceOf(status, id) === 'check' && status.check?.signatures[id] !== status.now[id]

const doubts = new WeakMap<NodeChanged, NodeChanged>()

/** Always the same object for the same light, so that the node isn't drawn again and again. */
function doubted(light: NodeChanged): NodeChanged {
  const known = doubts.get(light) ?? { ...light, state: 'stale', text: '' }
  doubts.set(light, known)
  return known
}

export const useLight = (id: string): NodeChanged | null => useStatus((status) => lightOf(status, id))

/** The light is quicker than the result. Until that arrives, the node shows an older one, or none. */
export function isBusy(status: Status, id: string): boolean {
  // A run of this page can make a workflow green that was opened just now, or be over before the page hears of it. Then
  // the results come with the next check.
  const waits = status.asking || status.checking || !(status.check || status.trouble)
  const light = waits && !status.shown[id]?.fresh && lightOf(status, id)
  return !!light && GOOD.includes(light.state)
}

export const useBusy = (id: string): boolean => useStatus((status) => isBusy(status, id))

/** Did the last run cover all of the graph on the screen, as it is now, for all items? */
export function isCurrent({ run, now }: Status): boolean {
  if (!run || run.info.only || run.ended === null) return false
  const ids = Object.keys(now)
  return ids.length === Object.keys(run.signatures).length && ids.every((id) => run.signatures[id] === now[id])
}

/** The id under which the server knows all items of this node: a run, or the last check. */
export function resultsOf(status: Status, id: string): string | null {
  const source = sourceOf(status, id)
  return (source === 'run' ? status.run?.info.id : source && status.check?.id) || null
}

// --- checks ---

/** Any name for this page. A newer check of the same page ends the older one on the server. */
const client = Math.random().toString(36).slice(2)
/** Counts the checks: a newer one can reach the server first. */
let sent = 0
let timer: ReturnType<typeof setTimeout> | undefined
let older = new AbortController()
/** What was checked last, as text */
let checked = ''

/** Checks the graph after every change that can matter. Returns a function that ends it. */
export function watchFlow(): () => void {
  let graph: Graph | null = null
  checked = ''
  const look = (state: { graph: Graph; folder: string | null }) => {
    if (state.graph === graph) return
    graph = state.graph
    const now = signatures(catalog(), state.graph) // of a report, they depend on the name of the workflow
    const text = JSON.stringify([withoutLooks(state.graph), now, state.folder])
    if (text === checked) return
    checked = text
    const kept = ([id, one]: [string, Shown]) => [
      id,
      one.fresh && now[id] !== get().now[id] ? { ...one, fresh: false } : one,
    ]
    set({ now, shown: Object.fromEntries(Object.entries(get().shown).map(kept)) })
    clearTimeout(timer)
    timer = setTimeout(check, CHECK_AFTER)
  }
  look(useFlow.getState())
  const ends = [
    useFlow.subscribe(look),
    // The signatures depend on what the nodes are, and the page may hear that later.
    useLibrary.subscribe(() => {
      graph = null
      look(useFlow.getState())
    }),
  ]
  return () => {
    for (const end of ends) end()
  }
}

export async function check(): Promise<void> {
  clearTimeout(timer)
  older.abort()
  older = new AbortController()
  const { signal } = older
  const at = performance.now()
  const { graph, folder } = useFlow.getState()
  const { now, givenUp } = get()
  if (!graph.nodes.some(isStep)) {
    set({ check: null, checking: false, trouble: null, shown: {}, from: {} })
    return
  }
  set({ checking: true })
  try {
    // With the places of the nodes: a result that is downloaded carries the workflow of its check.
    const body = {
      workflow: toWorkflow(graph),
      folder,
      client,
      number: ++sent,
      after: shownBy(get()),
      continue_without: givenUp,
    }
    const found = await ask<CheckResult>('/api/check', { body, signal })
    if (signal.aborted) return
    const { results: id, problems, samples, models, computers, programs } = found
    const lights = byNode(found.nodes)
    const latest = { id, at, signatures: now, lights, problems, samples, models, computers, programs }
    set({ check: latest, checking: false, trouble: null })
    sessionStorage.setItem(LAST, id)
    await showItem()
  } catch (problem) {
    if (signal.aborted) return
    const why = explain(problem)
    // The page says elsewhere that the server is gone, and checks again when it is back.
    set({ checking: false, trouble: ['offline', 'locked'].includes(why.code) ? null : why })
  }
}

/**
 * Whose results the page shows now. The next check hands on what has no newer result, for every item. A run counts
 * only until a check has seen what it made.
 */
function shownBy({ run, check }: Status): string[] {
  const mine = run && !run.info.only && run.opened === useFlow.getState().opened
  const unseen = mine && (run.ended === null || !check || check.at < run.ended) ? [run.info.id] : []
  const last = check?.id ?? sessionStorage.getItem(LAST) // the page was loaded again
  return last ? [...unseen, last] : unseen
}

/** Another workflow comes. Its nodes may have the same names, but they have nothing to do with these results. */
export function forgetResults() {
  sessionStorage.removeItem(LAST)
  checked = '' // the same workflow may come again, and needs its results again
  set({ item: null, givenUp: [], check: null, shown: {}, from: {} })
}

const byNode = (list: NodeChanged[]): Lights => Object.fromEntries(list.map((each) => [each.node, each]))

// --- the watched item ---

let looking = false
let again = false
let looked = 0
let pause: ReturnType<typeof setTimeout> | undefined

export function watchItem(key: string | null) {
  if (key === get().item) return
  set({ item: key })
  void showItem()
}

/** Asks what every node made of the watched item. One question at a time, and at the end once more if needed. */
export async function showItem(): Promise<void> {
  endPause()
  again = true
  set({ asking: true })
  if (looking) return
  looking = true
  try {
    while (again) {
      again = false
      looked = performance.now()
      await lookOnce()
    }
  } catch {
    // The results are forgotten or the server is gone. The next check brings new ones.
  } finally {
    looking = false
    if (!pause) set({ asking: false })
  }
}

function showItemSoon() {
  endPause()
  set({ asking: true })
  pause = setTimeout(() => void showItem(), Math.max(0, looked + LOOK_EVERY - performance.now()))
}

function endPause() {
  clearTimeout(pause)
  pause = undefined
}

/** Without the run and the check from before the last change. */
function upToDate(status: Status): Status {
  const { run, check, now } = status
  const same = (of: Signatures, ids: string[]) => ids.every((id) => of[id] === now[id])
  return {
    ...status,
    run: run && same(run.signatures, Object.keys(run.signatures)) ? run : null,
    check: check && same(check.signatures, Object.keys(now)) ? check : null,
  }
}

async function lookOnce() {
  const { item } = get()
  // Which one is the first? After the user chose other files, older results would name one of those before.
  const start = item === null ? upToDate(get()) : get()
  const { run, check } = start
  const { opened } = useFlow.getState()
  const sources = new Set(Object.keys(start.now).map((id) => sourceOf(start, id)))
  const view = (id: string) => ask<ItemView>(`/api/results/${id}/item`, { query: { key: item } })
  const maybe = (id: string) => view(id).catch(() => null) // the server may have forgotten it
  const askRun = run && covers(run.info, item) && (sources.has('run') || run.info.only)
  const [ofRun, ofCheck] = await Promise.all([
    askRun ? (sources.has('run') ? view : maybe)(run.info.id) : null,
    check && (sources.has('check') || !askRun ? view : maybe)(check.id), // during a run: what was there before
  ])
  if (get().item !== item || useFlow.getState().opened !== opened) {
    again = true
    return
  }
  // Meanwhile, a newer run or check may have come. What the answers say is about those that were asked.
  const status = { ...get(), run, check }
  // At its very beginning, a run doesn't know its items yet.
  const key = (sources.has('check') || !ofRun?.key ? ofCheck : ofRun)?.key || item
  if (!key && !ofCheck) return // nobody can say yet. The next check can
  const known: Known = {
    key,
    byRun: ofRun?.key === key ? ofRun : null,
    byCheck: ofCheck?.key === key ? ofCheck : null, // before other files were chosen, there may have been another one
    names: { run: run?.info.id ?? '', check: check?.id ?? '' },
  }
  const [shown, from]: [Record<string, Shown>, Record<string, string>] = [{}, {}]
  for (const id of Object.keys(status.now)) {
    const best = resultOf(status, known, id)
    if (best) [shown[id], from[id]] = best
  }
  set({ item: key, shown, from })
}

/** What the last run and the last check say about the watched item */
type Known = {
  key: string | null
  byRun: ItemView | null
  byCheck: ItemView | null
  names: { run: string; check: string }
}

/** The best that there is to show for a node, and the run or the check that can send it as a file. */
function resultOf(status: Status, { key, byRun, byCheck, names }: Known, id: string): [Shown, string] | null {
  const [old, ran, last] = [status.shown[id], byRun?.nodes[id], byCheck?.nodes[id]]
  const found = (sourceOf(status, id) === 'run' && ran) || last
  if (!found) return null
  const unchanged = status.check?.signatures[id] === status.now[id] // since the check
  if (good(found)) {
    const fresh = found === ran || unchanged
    return [fresh && same(old, found) ? old : { ...found, fresh }, found === ran ? names.run : names.check]
  }
  // A run of this item alone knows more than the check, which knows that the others are missing.
  const alone = status.run?.info.only && isSame(status, id) ? good(ran) : null
  if (key && alone) return [{ ...alone, fresh: true, partial: key }, names.run]
  if (key && old?.partial === key)
    return [{ ...found, ...made(old), partial: key, fresh: false }, status.from[id] ?? '']
  // What was there before stays in sight. If nothing has changed, it isn't even old.
  const waits = found.state === 'waiting' || found.state === 'running'
  const ready = good(last)
  const older = ready ?? last?.older
  return [{ ...found, ...(older && made(older)), fresh: waits && !!ready && unchanged }, names.check]
}

const good = (result: ItemResult | undefined): ItemResult | null =>
  result && GOOD.includes(result.state) ? result : null

const made = ({ outputs }: Pick<ItemResult, 'outputs'>) => ({ outputs })

/** A run may be limited to some items. */
const covers = ({ only }: RunInfo, item: string | null): boolean => !only || (item !== null && only.includes(item))

const isSame = ({ run, now }: Status, id: string): boolean => run?.signatures[id] === now[id]

/** Keeps the old object if nothing changed, so that the node isn't drawn again. */
function same(old: Shown | undefined, found: ItemResult): old is Shown {
  if (!old?.fresh || old.key !== found.key || old.state !== found.state) return false
  const ids = (result: ItemResult) => Object.values(result.outputs).flatMap((items) => items.map((item) => item.id))
  return !old.partial && ids(old).join() === ids(found).join()
}

// --- runs ---

const STORED = 'nodoscope.runs'

/** The runs of this page and the graph they began with. They survive a reload. */
function mine(): Record<string, Signatures> {
  try {
    return JSON.parse(sessionStorage.getItem(STORED) ?? '{}')
  } catch {
    return {}
  }
}

export type RunOptions = {
  /** Only this item. The results are partial */
  only?: string
  /** Only this node and what it needs */
  to?: string
  /** Go on without these items, from now on */
  without?: string[]
  /** Nobody asked for it, so the user hears nothing of it if all is well */
  quiet?: boolean
}

export async function run({ only, to, without = [], quiet = false }: RunOptions = {}): Promise<RunInfo> {
  const { graph, folder } = useFlow.getState()
  const givenUp = [...new Set([...get().givenUp, ...without])]
  set({ givenUp })
  const needed = to ? before(graph, to) : null
  const part = needed
    ? {
        ...graph,
        nodes: graph.nodes.filter((node) => needed.has(node.id)),
        wires: graph.wires.filter((each) => needed.has(each.target)),
      }
    : graph
  const info = await ask<RunInfo>('/api/runs', {
    body: {
      workflow: toWorkflow(part),
      folder,
      only: only === undefined ? null : [only],
      first: get().item,
      continue_without: givenUp,
      quiet,
    },
  })
  here.add(info.id)
  const runs = Object.entries({ ...mine(), [info.id]: signatures(catalog(), part) }).slice(-REMEMBER)
  sessionStorage.setItem(STORED, JSON.stringify(Object.fromEntries(runs)))
  // The run may have begun before this answer arrived. Its first events were for an unknown run then.
  void ask<RunView>(`/api/runs/${info.id}`).then(join, () => {})
  return info
}

/** Runs that were started since the page was loaded */
const here = new Set<string>()

/** The run of this page that has ended between these two moments, if there is one. */
export function justEnded({ run }: Status, { run: old }: Status): MyRun | null {
  const known = old?.info.id === run?.info.id
  if (!run || run.ended === null || (known && old?.ended !== null)) return null
  // A short one may end before the page hears that it began.
  return known || here.has(run.info.id) ? run : null
}

export const stop = (id: string): Promise<RunInfo> => ask<RunInfo>(`/api/runs/${id}/stop`, { method: 'POST' })

/** Takes over what the server says about a run, if it is one of this page. */
function join({ info, nodes, n }: RunView) {
  const began = mine()[info.id]
  const last = get().run
  if (!began || info.state === 'queued' || (last && last.info.created > info.created)) return
  const known = last?.info.id === info.id ? last : null
  if (known && known.n > n) return
  const ended = isOpen(info) ? null : (known?.ended ?? performance.now())
  const opened = known?.opened ?? useFlow.getState().opened
  set({ run: { info, opened, signatures: began, lights: settled(byNode(nodes), info), n, ended } })
  // A short run may be over before this page hears that it began.
  if (ended !== null && !known?.ended) void check()
  else showItemSoon()
  const missed = early.filter((event) => event.run === info.id)
  early = early.filter((event) => event.run !== info.id)
  missed.forEach(hear)
  // Also the news that it is over can be quicker than this answer.
  if (get().runs.some((each) => each.id === info.id && !isOpen(each))) gotRuns(get().runs)
}

/** A run that was stopped leaves nodes that would wait forever. */
function settled(lights: Lights, info: RunInfo): Lights {
  if (isOpen(info)) return lights
  const waits = (light: NodeChanged) => light.state === 'waiting' || light.state === 'running'
  return Object.fromEntries(
    Object.entries(lights).map(([id, light]) => [id, waits(light) ? { ...light, state: 'stale' } : light]),
  )
}

const waiting = (node: string): NodeChanged => ({
  type: 'node',
  node,
  state: 'waiting',
  done: 0,
  total: null,
  cached: 0,
  failed: 0,
  skipped: 0,
  warned: 0,
  share: 0,
  left: null,
  text: '',
  missing: [],
})

/** The last events of runs that this page can't name yet. They overtake the answer that names its own run. */
let early: Event[] = []

function hear(news: Event) {
  const { run: id, n, event } = news
  const { run, runs, doing } = get()
  if (event.type === 'run_started' && run?.info.id !== id) {
    const [began, info] = [mine()[id], runs.find((each) => each.id === id)]
    const lights = byNode(event.nodes.map(waiting))
    const { opened } = useFlow.getState()
    if (began && info) set({ run: { info, opened, signatures: began, lights, n, ended: null }, doing: {} })
    return
  }
  if (run?.info.id !== id) {
    if (event.type !== 'progress') early = [...early, news].slice(-EARLY)
    return
  }
  if (n <= run.n) return
  if (event.type === 'node') {
    set({ run: { ...run, n, lights: { ...run.lights, [event.node]: event } } })
    if (event.done || event.failed || event.skipped) showItemSoon()
  } else if (event.type === 'progress') {
    set({ run: { ...run, n }, doing: { ...doing, [event.node]: event.text } })
  } else if (event.type === 'run_finished') {
    const info = { ...run.info, state: event.state, seconds: event.seconds }
    set({ run: { ...run, info, n, lights: settled(run.lights, info), ended: performance.now() }, doing: {} })
    void check()
  }
}

// --- news of the server ---

/** All but what is about models and programs. */
export function receive(news: Exclude<News, { type: 'model' | 'model_gone' | 'program' }>) {
  if (news.type === 'event') hear(news.event)
  else if (news.type === 'runs') gotRuns(news.runs)
  else if (news.type === 'sample') gotSample(news.sample)
  else greet(news)
}

/** At the beginning, and after every interruption. */
function greet({ version, pictures, runs, current }: Hello) {
  const known = get().version
  drawnWith(pictures)
  set({ version: known ?? version, updated: known !== null && known !== version })
  gotRuns(runs)
  if (current) join(current)
}

function gotRuns(runs: RunInfo[]) {
  const { run } = get()
  if (!run) {
    set({ runs })
    return
  }
  // A run that ended with a mistake in Nodoscope sends no last event. After a restart, the server doesn't know it.
  const info = runs.find((each) => each.id === run.info.id) ?? { ...run.info, state: 'stopped' as const }
  if (run.ended !== null || isOpen(info)) {
    set({ runs, run: { ...run, info } })
    return
  }
  set({ runs, run: { ...run, info, lights: settled(run.lights, info), ended: performance.now() }, doing: {} })
  void check()
}

// --- sample data ---

/** How often the server has told us something about each of them. An answer from before the last news is an old one. */
const told = new Map<string, number>()

function gotSample(sample: SampleInfo) {
  told.set(sample.id, (told.get(sample.id) ?? 0) + 1)
  const old = get().samples[sample.id]
  set({ samples: { ...get().samples, [sample.id]: sample } })
  if (sample.state === 'here' && old?.state !== 'here') void check()
}

/** Takes over the answer, unless there were news in the meantime. */
async function askForSamples(question: () => Promise<SampleInfo[]>) {
  const before = new Map(told)
  for (const sample of await question()) if (told.get(sample.id) === before.get(sample.id)) gotSample(sample)
}

/** Which of it is on this computer? */
export const loadSamples = () => askForSamples(() => ask<SampleInfo[]>('/api/samples'))

/** Downloads it. */
export const getSample = (id: string) =>
  askForSamples(async () => [await ask<SampleInfo>(`/api/samples/${id}`, { method: 'POST' })])
