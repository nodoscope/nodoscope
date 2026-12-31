import type {
  CheckRequest,
  CheckResult,
  Event,
  Hello,
  ItemList,
  ItemResult,
  ItemView,
  JsonValue,
  Library,
  ModelInfo,
  NodeChanged,
  NodeState,
  OpenedWorkflow,
  Problem,
  ResultItem,
  RunInfo,
  RunRequest,
  RunView,
  TemplateInfo,
  Workflow,
} from '../api/contracts.gen'
import type { News } from '../api/news'
import { type Catalog, toCatalog } from '../graph/catalog'
import { toGraph } from '../graph/convert'
import { signatures } from '../graph/signature'

// The demo on the web site is the real editor, but nobody runs a server for it. This stands in for one: it knows what the
// real one has answered for some settings (scripts/demo.py), and plays that. It can't calculate anything, and it says
// so if somebody asks for something else. e2e/demo.spec.ts compares both.

/** What scripts/demo.py has written. */
export type Recording = {
  /** Of Nodoscope */
  version: string
  /** How dark parts of an image are made brighter. See shown() in core_nodes/_look.py */
  gamma: number
  library: Library
  scenes: Scene[]
  /** What there is besides. The demo can only list it */
  own: TemplateInfo[]
  models: ModelInfo[]
  /** What the takes have in common: they name places in this list */
  pool: (ItemResult | ItemList)[]
  /** Results with a page to look at, and with a file to save. The others would need too much space */
  pages: string[]
  files: string[]
}

/** A template, and the setting that a visitor can change to see new results. */
export type Scene = {
  template: TemplateInfo
  workflow: Workflow
  setting: { node: string; name: string; step: number }
  /** Nodes for which somebody still has to draw or count, with those that need them, and what the server says */
  open: Record<string, { text: string; problems: Problem[] }>
  takes: Take[]
}

/** A run with one value of this setting, for all images or for one of them. */
export type Take = {
  value: number
  only: string | null
  nodes: Record<string, { total: number; warned: number; seconds: number }>
  /** By item and node, what the node has made */
  items: Record<string, Record<string, number>>
  /** By node, its items */
  lists: Record<string, number>
}

/** The recording doesn't have this. `scene`: it would, with other settings. */
export class Unknown extends Error {
  readonly scene: Scene | undefined

  constructor(scene?: Scene) {
    super('This is not in the recording')
    this.scene = scene
  }
}

type Signatures = Record<string, string>
type Good = 'done' | 'cached'

/** What a page can ask about: what a check has found, or a run. */
type Results = {
  flow: Workflow
  scene: Scene
  signatures: Signatures
  /** The nodes that wait for somebody */
  open: Set<string>
  /** The only image that it is about */
  only: string | null
  /** The tasks that are finished, by node */
  good: Record<string, Map<string, Good>>
  /** What the page showed before */
  after: Results[]
}

type Job = { info: RunInfo; results: Results; events: Event[]; lights: Map<string, NodeChanged>; stopped: boolean }

const ALL = 'all' // the only task of a node that takes all images together. engine/graph.py has the same name
const LONGEST = 6 // seconds of a run. An ordinary laptop needs about as long for the five sample images
const SHORTEST = 0.12 // seconds of a node, so that everybody can see its light

export class StandIn {
  readonly recording: Recording
  private readonly tell: (news: News) => void
  private readonly wait: (seconds: number) => Promise<void>
  private readonly catalog: Catalog
  /** Takes by the signature of a node, and the image if it was the only one */
  private readonly takes = new Map<string, Take>()
  /** The signatures of nodes for which nobody has drawn or counted anything */
  private readonly open = new Set<string>()
  /** The ids of all results since the page was opened. Whatever is here doesn't have to be made again */
  private readonly cache = new Set<string>()
  private readonly results = new Map<string, Results>()
  private readonly jobs = new Map<string, Job>()
  private queue: Promise<void> = Promise.resolve()
  private count = 0

  constructor(recording: Recording, tell: (news: News) => void, wait = pause) {
    this.recording = recording
    this.tell = tell
    this.wait = wait
    this.catalog = toCatalog(recording.library)
    for (const scene of recording.scenes) {
      const signed = new Map<number, Signatures>()
      for (const take of scene.takes) {
        const known = signed.get(take.value) ?? this.sign(this.withValue(scene, take.value))
        signed.set(take.value, known)
        for (const node of Object.keys(take.nodes)) this.takes.set(keyOf(known[node] ?? '', take.only), take)
        for (const node of Object.keys(scene.open)) this.open.add(known[node] ?? '')
      }
    }
  }

  private withValue({ workflow, setting }: Scene, value: number): Workflow {
    const nodes = { ...workflow.nodes }
    const node = nodes[setting.node]
    if (node) nodes[setting.node] = { ...node, params: { ...node.params, [setting.name]: value } }
    return { ...workflow, nodes }
  }

  /** Two nodes have the same signature if they would make the same. What people call them doesn't matter here. */
  private sign(flow: Workflow): Signatures {
    const nodes = Object.entries(flow.nodes ?? {}).map(([name, use]) => {
      const info = this.catalog.byId.get(use.type)
      const usual = (info?.params ?? []).map((param): [string, JsonValue] => [param.name, param.default ?? null])
      const given = Object.entries(use.params ?? {}).map(([key, value]): [string, JsonValue] => [key, rounded(value)])
      return [name, { ...use, title: null, params: Object.fromEntries([...usual, ...given]) }]
    })
    return signatures(this.catalog, toGraph({ ...flow, name: '', nodes: Object.fromEntries(nodes) }))
  }

  /** The recording of a node with exactly these settings. */
  private takeOf(signature: string | undefined, only: string | null): Take | undefined {
    return this.takes.get(keyOf(signature ?? '', only))
  }

  /** The recording that has this node, whatever its settings are. It tells which images there are. */
  private likely(name: string, results: Results): Take | undefined {
    const exact = this.takeOf(results.signatures[name], results.only)
    const same = (take: Take) => take.only === results.only && name in take.nodes
    const { workflow, takes } = results.scene
    const type = results.flow.nodes?.[name]?.type
    return exact ?? (type === workflow.nodes?.[name]?.type ? takes.find(same) : undefined)
  }

  /** Where a workflow comes from, also if the visitor has changed much of it. */
  private sceneOf(flow: Workflow): Scene {
    const alike = ({ workflow }: Scene) =>
      Object.entries(flow.nodes ?? {}).filter(([name, { type }]) => workflow.nodes?.[name]?.type === type).length
    return this.recording.scenes.reduce((best, each) => (alike(each) > alike(best) ? each : best))
  }

  /** Nothing is finished yet. */
  private resultsFor(flow: Workflow, only: string | null, after: Results[] = []): Results {
    const [scene, signatures] = [this.sceneOf(flow), this.sign(flow)]
    const open = new Set<string>()
    for (const name of inOrder(flow)) {
      const behind = (flow.wires ?? []).some(({ from, to }) => to[0] === name && open.has(from[0]))
      if (name in scene.open && (behind || this.open.has(signatures[name] ?? ''))) open.add(name)
    }
    return { flow, scene, signatures, open, only, good: {}, after }
  }

  // --- checks and runs ---

  check({ workflow, only, after = [] }: CheckRequest): CheckResult {
    const known = after.map((id) => this.results.get(id)).filter((each) => each !== undefined)
    const results = this.resultsFor(workflow, only?.[0] ?? null, known)
    const nodes = Object.entries(workflow.nodes ?? {}).map(([name, { mode }]): NodeChanged => {
      if (mode === 'mute' || results.open.has(name)) return idle(name, results)
      const tasks = this.tasksOf(name, results)
      const done = new Map(
        tasks.filter((task) => this.isDone(name, task, results)).map((task) => [task, 'cached' as const]),
      )
      results.good[name] = done
      const all = tasks.length > 0 && done.size === tasks.length
      return this.lightOf(name, results, all ? 'cached' : 'stale')
    })
    this.count += 1
    const id = `look-${this.count}`
    this.results.set(id, results)
    const problems = [...results.open].flatMap((name) => results.scene.open[name]?.problems ?? [])
    return { results: id, problems, nodes, samples: [], models: [], computers: [], programs: [] }
  }

  start({ workflow, only, quiet = false }: RunRequest): RunInfo {
    const results = this.resultsFor(workflow, only?.[0] ?? null)
    const names = this.namesIn(results)
    if (!names.length || (only?.length ?? 1) !== 1) throw new Unknown()
    if (names.some((name) => !this.takeOf(results.signatures[name], results.only))) throw new Unknown(results.scene)
    this.count += 1
    const info: RunInfo = {
      id: `run-${this.count}`,
      name: workflow.name ?? '',
      state: 'queued',
      created: new Date().toISOString(),
      seconds: null,
      only: only ?? null,
      saved: null,
      message: '',
      quiet,
    }
    const lights = new Map(
      Object.keys(workflow.nodes ?? {}).map((name) => [
        name,
        names.includes(name) ? light(name, 'waiting') : idle(name, results),
      ]),
    )
    const job: Job = { info, results, events: [], lights, stopped: false }
    for (const name of names) results.good[name] = new Map()
    this.jobs.set(info.id, job)
    this.results.set(info.id, results)
    this.tellRuns()
    this.queue = this.queue.then(() => this.play(job))
    return info
  }

  stop(id: string): RunInfo {
    const job = this.job(id)
    if (job.info.state === 'queued') this.change(job, { state: 'stopped' })
    job.stopped = true
    this.tellRuns()
    return job.info
  }

  /** One node after the other, and each as long as it took when it was recorded, compared with the others. */
  private async play(job: Job): Promise<void> {
    if (job.stopped) return
    const { results } = job
    const names = this.namesIn(results)
    const began = performance.now()
    this.change(job, { state: 'running' })
    this.tellRuns()
    this.say(job, { type: 'run_started', nodes: names })
    for (const each of job.lights.values()) if (each.state !== 'waiting') this.say(job, each)
    const open = names.map((name) => ({ name, tasks: this.tasksOf(name, results) }))
    const works = open.filter(({ name, tasks }) => !tasks.every((task) => this.isDone(name, task, results)))
    const times = works.map(({ name }) => Math.max(SHORTEST, this.likely(name, results)?.nodes[name]?.seconds ?? 0))
    const pace = Math.min(1, LONGEST / times.reduce((sum, time) => sum + time, 0))
    let due = 0 // seconds since it began, so that small delays don't add up
    for (const { name, tasks } of open) {
      const good = results.good[name] ?? new Map<string, Good>()
      const at = works.findIndex((each) => each.name === name)
      if (at < 0) {
        for (const task of tasks) good.set(task, 'cached')
        this.show(job, name, 'cached')
        continue
      }
      this.show(job, name, 'running')
      for (const task of tasks) {
        const isThere = this.isDone(name, task, results)
        if (!isThere) {
          due += ((times[at] ?? 0) * pace) / tasks.length
          await this.wait(due - (performance.now() - began) / 1000)
        }
        if (job.stopped) break
        good.set(task, isThere ? 'cached' : 'done')
        for (const id of this.idsOf(name, task, results)) this.cache.add(id)
        this.show(job, name, good.size === tasks.length ? 'done' : 'running')
      }
      if (job.stopped) break
    }
    const seconds = Math.round(performance.now() - began) / 1000
    const state = job.stopped ? 'stopped' : 'done'
    this.change(job, { state, seconds })
    this.say(job, { type: 'run_finished', state, seconds })
    this.tellRuns()
  }

  private show(job: Job, name: string, state: NodeState) {
    const changed = this.lightOf(name, job.results, state)
    job.lights.set(name, changed)
    this.say(job, changed)
  }

  private say(job: Job, event: Event['event']) {
    const news = { run: job.info.id, n: job.events.length + 1, at: new Date().toISOString(), event }
    job.events.push(news)
    this.tell({ type: 'event', event: news })
  }

  private change(job: Job, changes: Partial<RunInfo>) {
    job.info = { ...job.info, ...changes }
  }

  private tellRuns() {
    this.tell({ type: 'runs', runs: this.runs() })
  }

  /** The nodes that take part, each after those that it needs. */
  private namesIn = ({ flow, open }: Results): string[] => inOrder(flow).filter((name) => !open.has(name))

  /** The images that a node works on one after the other, or all of them at once. */
  private tasksOf(name: string, results: Results): string[] {
    const take = this.likely(name, results)
    const made = Object.values(take?.items ?? {}).flatMap((nodes) => this.resultAt(nodes[name])?.key ?? [])
    return [...new Set(made)]
  }

  private isDone(name: string, task: string, results: Results): boolean {
    const ids = this.idsOf(name, task, results)
    return ids.length > 0 && ids.every((id) => this.cache.has(id))
  }

  /** What this task makes. Without a recording of these settings, nobody knows. */
  private idsOf(name: string, task: string, results: Results): string[] {
    const take = this.takeOf(results.signatures[name], results.only)
    const made = Object.values(take?.items ?? {}).map((nodes) => this.resultAt(nodes[name]))
    return made.flatMap((each) => (each?.key === task ? itemsOf(each).map(({ id }) => id) : []))
  }

  private lightOf(name: string, results: Results, state: NodeState): NodeChanged {
    const tasks = this.tasksOf(name, results)
    const good = results.good[name] ?? new Map<string, Good>()
    const cached = [...good.values()].filter((each) => each === 'cached').length
    const warned = good.size === tasks.length ? (this.likely(name, results)?.nodes[name]?.warned ?? 0) : 0
    return {
      ...light(name, state),
      done: good.size,
      total: tasks.length || null,
      cached,
      warned,
      share: tasks.length ? good.size / tasks.length : 0,
    }
  }

  private resultAt(place: number | undefined): ItemResult | undefined {
    return place === undefined ? undefined : (this.recording.pool[place] as ItemResult)
  }

  private job(id: string): Job {
    const found = this.jobs.get(id)
    if (!found) throw new Unknown()
    return found
  }

  // --- what a page asks ---

  runs = (): RunInfo[] => [...this.jobs.values()].map(({ info }) => info).reverse()

  run(id: string): RunView {
    const { info, lights, events } = this.job(id)
    return { info, nodes: [...lights.values()], n: events.length }
  }

  events = (id: string, after: number): Event[] => this.job(id).events.filter(({ n }) => n > after)

  workflowOf = (id: string): OpenedWorkflow => ({ workflow: this.job(id).results.flow, path: null, folder: null })

  hello = (): Hello => ({
    type: 'hello',
    version: this.recording.version,
    pictures: '',
    runs: this.runs(),
    current: null,
  })

  template(id: string): OpenedWorkflow {
    const scene = this.recording.scenes.find(({ template }) => template.id === id)
    if (!scene) throw new Unknown()
    return { workflow: scene.workflow, path: null, folder: null }
  }

  private find(id: string): Results {
    const found = this.results.get(id)
    if (!found) throw new Unknown()
    return found
  }

  item(id: string, wanted: string | null): ItemView {
    const results = this.find(id)
    const names = this.namesIn(results)
    const keys = Object.keys(names.map((name) => this.likely(name, results)).find((take) => take)?.items ?? {})
    const key = wanted !== null && keys.includes(wanted) ? wanted : (keys[0] ?? '')
    const nodes = names.flatMap((name): [string, ItemResult][] => {
      const found = this.madeOf(name, key, results)
      return found ? [[name, found]] : []
    })
    return { key, nodes: Object.fromEntries(nodes) }
  }

  private madeOf(name: string, key: string, results: Results): ItemResult | undefined {
    const found = this.resultAt(this.likely(name, results)?.items[key]?.[name])
    if (!found) return undefined
    const state = results.good[name]?.get(found.key)
    if (state) return { ...found, state }
    const older = this.olderOf(name, found.key, key, results)
    return { ...found, state: this.stateOf(name, results), said: [], outputs: {}, older }
  }

  /** Of a task that isn't finished. */
  private stateOf(name: string, results: Results): NodeState {
    const job = [...this.jobs.values()].find((each) => each.results === results)
    if (!job) return 'stale'
    return job.lights.get(name)?.state === 'running' ? 'running' : 'waiting'
  }

  /** What the page has shown there before the last changes. */
  private olderOf(name: string, task: string, key: string, results: Results): ItemResult['older'] {
    for (const each of results.after) {
      if (each.flow.nodes?.[name]?.type !== results.flow.nodes?.[name]?.type) continue
      if (each.good[name]?.has(task)) return { outputs: this.madeOf(name, key, each)?.outputs ?? {} }
      const before = this.olderOf(name, task, key, each)
      if (before) return before
    }
    return null
  }

  items(id: string, name: string): ItemList {
    const results = this.find(id)
    const place = this.likely(name, results)?.lists[name]
    const found = place === undefined ? undefined : (this.recording.pool[place] as ItemList)
    if (!found) throw new Unknown()
    const good = results.good[name] ?? new Map<string, Good>()
    const open = this.stateOf(name, results)
    // Before a node has looked at all images together, nobody knows which ones it will have something to say about.
    if (this.tasksOf(name, results).includes(ALL) && !good.has(ALL))
      return { keys: [ALL], states: [open], warnings: {} }
    return { ...found, states: found.keys.map((key) => good.get(key) ?? good.get(ALL) ?? open) }
  }

  /** Files that nodes have made, by their id. */
  file(id: string): ResultItem | undefined {
    return this.recording.pool
      .flatMap((each) => ('outputs' in each ? itemsOf(each) : []))
      .find((each) => each.id === id)
  }
}

/** All nodes that aren't switched off, each after those that it needs. */
function inOrder(flow: Workflow): string[] {
  const names = Object.entries(flow.nodes ?? {}).flatMap(([name, { mode }]) => (mode === 'mute' ? [] : [name]))
  const needs = (name: string) => (flow.wires ?? []).flatMap(({ from, to }) => (to[0] === name ? [from[0]] : []))
  const order: string[] = []
  const add = (name: string, open: string[] = []) => {
    if (order.includes(name) || open.includes(name) || !names.includes(name)) return
    for (const each of needs(name)) add(each, [...open, name])
    order.push(name)
  }
  for (const name of names) add(name)
  return order
}

const itemsOf = ({ outputs }: ItemResult): ResultItem[] => Object.values(outputs ?? {}).flat()

const pause = (seconds: number) => new Promise<void>((done) => setTimeout(done, 1000 * seconds))

const keyOf = (signature: string, only: string | null): string => (only === null ? signature : `${signature} ${only}`)

/** A slider can give 0.8500000000000001. */
const rounded = (value: JsonValue): JsonValue => (typeof value === 'number' ? Number(value.toFixed(6)) : value)

/** A node that takes no part, because it is switched off or waits for somebody. */
const idle = (name: string, { open, scene }: Results): NodeChanged =>
  open.has(name) ? { ...light(name, 'open'), text: scene.open[name]?.text ?? '' } : light(name, 'muted')

const light = (node: string, state: NodeState): NodeChanged => ({
  type: 'node',
  node,
  state,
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
