import type { Input, JsonValue, ModelCard, NodeInfo } from '../api/contracts.gen'
import { approach, focusNode, hasPointer, here, lookAt, middle, showNodes, toCanvas } from '../canvas/view'
import { fromText, paste as pasteInto, toText } from '../graph/clipboard'
import { before, connect, infoOf, matching, whyNot } from '../graph/connect'
import * as edits from '../graph/edit'
import { readerFor } from '../graph/files'
import { behind, boundsOf, freeBelow, inTheWay, stepAt } from '../graph/places'
import { tidy as inColumns } from '../graph/tidy'
import {
  type FlowNode,
  type FlowWire,
  type Graph,
  isStep,
  type Mode,
  type Point,
  type Port,
  STEP_WIDTH,
  type StepNode,
  stepOf,
} from '../graph/types'
import { t } from '../i18n'
import { useFlow } from './flow'
import { catalog } from './library'
import { type Adding, attempt, say, useScreen } from './screen'
import { isOpen, type RunOptions, run, stop, useStatus, watchItem } from './status'

// What the user can do. Buttons, menus and shortcuts all come here, so the same thing always does the same.

const { getState: flow } = useFlow
const edit = (...args: Parameters<ReturnType<typeof flow>['edit']>) => flow().edit(...args)
const graph = () => flow().graph

export const selection = (): string[] => edits.selectedIds(graph())
/** What kind of node this is, if it is one that the server knows. */
export const typeOf = (id: string | null | undefined): string | undefined =>
  id ? infoOf(catalog(), graph(), id)?.id : undefined
const selectedSteps = (): string[] => {
  const { nodes } = graph()
  return nodes.filter((node) => node.selected && isStep(node)).map((node) => node.id)
}

export const undo = () => flow().undo()
export const redo = () => flow().redo()

// --- adding ---

const FIRST_PORT = 53 // pixels from the top of a node to the middle of its first port
const BETWEEN = 64 // pixels between two nodes in a row
const STEP = 28

/** Move it until it doesn't cover another node exactly. */
function freePlace(at: Point): Point {
  let place = at
  const taken = (one: Point) =>
    graph().nodes.some((node) => Math.abs(node.position.x - one.x) < STEP && Math.abs(node.position.y - one.y) < STEP)
  while (taken(place)) place = { x: place.x + STEP, y: place.y + STEP }
  return place
}

/** From the search. `at` is a point of the window. */
export function addFromSearch(info: NodeInfo, { at, end, into, beside }: Adding) {
  if (beside) {
    addFromList(info)
    return
  }
  const point = toCanvas(at)
  const wire = into && graph().wires.find((each) => each.id === into)
  if (wire) {
    const place = freePlace({ x: point.x - STEP_WIDTH / 2, y: point.y - FIRST_PORT })
    const node = edits.newStep(graph(), info, place)
    edit((old) => insert(edits.add(old, [node]), info, node.id, wire))
    return
  }
  const port = end && matching(catalog(), info, end.type, end.side)
  const left = end?.side === 'input' ? point.x - STEP_WIDTH : point.x
  const node = edits.newStep(graph(), info, freePlace({ x: left, y: point.y - (end ? FIRST_PORT : 16) }))
  edit((old) => {
    const more = edits.add(old, [node])
    if (!end || !port) return more
    const [loose, own] = [
      { node: end.node, port: end.port },
      { node: node.id, port },
    ]
    const [from, to] = end.side === 'output' ? [loose, own] : [own, loose]
    return connect(catalog(), more, from, to)
  })
}

/** Connects a new node to both ends of the wire that it was put into, as far as the types allow. */
function insert(old: Graph, info: NodeInfo, id: string, wire: FlowWire): Graph {
  const start = { node: wire.source, port: wire.sourceHandle ?? '' }
  const end = { node: wire.target, port: wire.targetHandle ?? '' }
  const input = info.inputs.find((port) => !whyNot(catalog(), old, start, { node: id, port: port.name }))
  const half = input ? connect(catalog(), old, start, { node: id, port: input.name }) : old
  const output = info.outputs.find((port) => !whyNot(catalog(), half, { node: id, port: port.name }, end))
  return output ? connect(catalog(), half, { node: id, port: output.name }, end, wire.id) : half
}

/**
 * From the list of nodes, or with the keyboard. If one node is selected and its result fits, the new one goes next to it
 * and is connected. So a workflow can be put together with clicks alone, or with keys alone.
 */
export function addFromList(info: NodeInfo) {
  const [first, ...others] = selectedSteps()
  const old = first && !others.length ? stepOf(graph(), first) : undefined
  const outputs = (old && catalog().byId.get(old.data.type)?.outputs) ?? []
  const output = outputs.find((port) => matching(catalog(), info, port.type, 'output'))
  if (!old || !output) {
    const { x, y } = toCanvas(middle())
    const node = edits.newStep(graph(), info, freePlace({ x: x - STEP_WIDTH / 2, y: y - 80 }))
    edit((all) => edits.add(all, [node]))
    return
  }
  const node = edits.newStep(graph(), info, behind(old, graph().nodes, BETWEEN))
  const port = matching(catalog(), info, output.type, 'output') ?? ''
  const from = { node: old.id, port: output.name }
  edit((all) => connect(catalog(), edits.add(all, [node]), from, { node: node.id, port }))
  setTimeout(() => lookAt([old.id, node.id])) // as soon as the canvas has it
}

/** Dropped on the canvas from the list. */
export function addAt(info: NodeInfo, at: Point) {
  const { x, y } = toCanvas(at)
  const node = edits.newStep(graph(), info, { x: x - 40, y: y - 16 })
  edit((old) => edits.add(old, [node]))
}

/** A node that reads these files. If they are about images, such as plots on a map, it gets those of the workflow. */
export function addWithFiles(type: string, paths: string[], at?: Point, together: string[] = []): string | undefined {
  const info = catalog().byId.get(type)
  const port = info?.inputs.find((each) => each.picker)
  if (!info || !port) return undefined
  const value = paths.length === 1 ? (paths[0] ?? '') : paths
  const on = at && stepUnder(at)
  if (on?.data.type === type && !together.includes(on.id)) {
    setFiles(on.id, port.name, value)
    goTo(on.id)
    return on.id
  }
  const steps = graph().nodes.filter(isStep)
  const waits = steps.some(({ data }) => data.type === type && data.params[port.name] === undefined)
  const drawn = waits ? undefined : [on, ...steps].find((step) => readerFor(step)?.type === type && isOn(step))
  if (drawn) {
    say('info', t('drop.instead', { file: paths[0]?.split(/[\\/]/).at(-1) ?? '' }))
    setFiles(drawn.id, port.name, value, type)
    goTo(drawn.id)
    return drawn.id
  }
  const images = info.inputs.some((each) => each.type === 'Image') ? onlyImages() : null
  const node = addWith(info, port.name, value, at ?? here(), images, together)
  lookInto(node)
  return node
}

const stepUnder = (at: Point) => stepAt(graph().nodes, toCanvas(at))
const isOn = (step: StepNode | undefined) => step?.data.mode === 'run'

/** Where the node under the pointer takes a model. */
export function modelUnder(at: Point): Port | null {
  const node = stepUnder(at)
  const port =
    node &&
    catalog()
      .byId.get(node.data.type)
      ?.inputs.find(({ models }) => models.length)
  return node && port ? { node: node.id, port: port.name } : null
}

/** The images that the workflow loads, unless there are several nodes for that. */
function onlyImages(): Port | null {
  const loads = graph().nodes.filter((node) => isStep(node) && node.data.type === 'core.load_images')
  return loads.length === 1 && loads[0] ? { node: loads[0].id, port: 'image' } : null
}

/** A node that uses this model. `from`: the images that it should look at. False if there is no node for such models. */
export function addWithModel({ id, task }: ModelCard, at: Point = here(), from: Port | null = null): boolean {
  const suits = (port: Input) => port.models.includes(task)
  const info = catalog().nodes.find(({ inputs }) => inputs.some(suits))
  const port = info?.inputs.find(suits)
  if (info && port) addWith(info, port.name, id, at, from)
  return !!port
}

/**
 * If a node of this kind waits for such a value, that one gets it. `from`: what goes into it, unless something does.
 * `together`: nodes that came just now, so nobody could see them when choosing the place.
 */
function addWith(
  info: NodeInfo,
  port: string,
  value: JsonValue,
  at: Point,
  from: Port | null = null,
  together: string[] = [],
): string {
  const connected = (old: Graph, node: string): Graph => {
    const input = info.inputs.find(({ name }) => from && !whyNot(catalog(), old, from, { node, port: name }))
    const has = old.wires.some((wire) => wire.target === node && wire.targetHandle === input?.name)
    return from && input && !has ? connect(catalog(), old, from, { node, port: input.name }) : old
  }
  const steps = graph()
    .nodes.filter(isStep)
    .filter((node) => node.data.type === info.id)
  const empty = steps.find((node) => node.data.params[port] === undefined)
  if (empty) {
    edit((old) => connected(edits.setParam(old, empty.id, info, port, value), empty.id))
    goTo(empty.id)
    return empty.id
  }
  const { nodes } = graph()
  const { x, y } = toCanvas(at)
  const place = { x: x - 40, y: y - 16 }
  const source = from && stepOf(graph(), from.node)
  const inRow = source && (together.includes(source.id) || inTheWay(nodes, place))
  const below = freeBelow(
    place,
    nodes.filter(({ id }) => together.includes(id)),
  )
  const free = inRow ? behind(source, nodes, BETWEEN) : freePlace(below)
  const node = edits.newStep(graph(), info, free, { [port]: value })
  edit((old) => connected(edits.add(old, [node]), node.id))
  if (source) setTimeout(() => lookAt([source.id, node.id])) // as soon as the canvas has it
  return node.id
}

export function addNote(at: Point = here()) {
  const note = edits.newNote(graph(), toCanvas(at))
  edit((old) => edits.add(old, [note]))
}

/** Around the selected nodes. */
export function addFrame(at: Point = here()) {
  const frame = edits.newFrame(graph(), t('frame.title'), selection(), toCanvas(at))
  edit((old) => edits.add(old, [frame]))
}

export const openSearch = (adding: Adding = { at: here(), beside: !hasPointer() }) => useScreen.setState({ adding })

// --- changing ---

/** Changes with the same `merge` shortly after each other are one step for undo. Without it, each one is a step. */
export function setParam(node: string, name: string, value: JsonValue, merge = `${node}.${name}`) {
  const info = catalog().byId.get(stepOf(graph(), node)?.data.type ?? '')
  edit((old) => edits.setParam(old, node, info, name, value), merge)
}

/** Files for a node that is there already. With another `type`, it becomes a node of that kind and keeps its wires. */
export function setFiles(node: string, port: string, value: JsonValue, type?: string) {
  const info = catalog().byId.get(type ?? '')
  if (info) {
    const params = { [port]: value }
    edit((old) => edits.changeSteps(old, [node], () => ({ type: info.id, version: info.version, params })))
    if (useScreen.getState().watched === node) useScreen.setState({ drawing: false })
  } else setParam(node, port, value, '')
  lookInto(node)
}

/**
 * Runs a node that reads files, so that the user sees at once what is in them. Nobody asked for it, so it doesn't get in
 * the way of another run, and what else the node may need is no reason for a message.
 */
function lookInto(node: string) {
  if (before(graph(), node).size > 1) return
  // The first of the new images. The one that was watched may still be known to a node with old files.
  if (infoOf(catalog(), graph(), node)?.outputs[0]?.type === 'Image') watchItem(null)
  if (useStatus.getState().runs.some(isOpen)) return
  void run({ to: node, quiet: true }).catch(() => {})
}

export const setMode = (mode: Exclude<Mode, 'run'>, ids = selectedSteps()) =>
  ids.length && edit((old) => edits.toggleMode(old, ids, mode))

export const collapse = (ids = selectedSteps()) => ids.length && edit((old) => edits.toggleCollapsed(old, ids))

export const setColour = (colour: string | null, ids = selection()) => edit((old) => edits.setColour(old, ids, colour))

/** The selected nodes, or all of them if there aren't several. */
export function tidy() {
  const ids = selectedSteps()
  edit((old) => inColumns(old, ids))
  if (ids.length < 2) setTimeout(() => showNodes()) // as soon as the canvas has moved them
}

export const setText = (id: string, text: string) => edit((old) => edits.setText(old, id, text))

export function removeSelected() {
  const wires = graph().wires.filter((each) => each.selected)
  const nodes = selection()
  if (nodes.length || wires.length)
    edit((old) =>
      edits.remove(
        old,
        nodes,
        wires.map((each) => each.id),
      ),
    )
}

export const removeWire = (id: string) => edit((old) => edits.remove(old, [], [id]))

export function selectAll() {
  const change = <T extends { selected?: boolean }>(each: T): T => (each.selected ? each : { ...each, selected: true })
  useFlow.setState({ graph: { ...graph(), nodes: graph().nodes.map((node): FlowNode => change(node)) } })
}

export const select = (ids: string[]) => useFlow.setState({ graph: edits.onlySelect(graph(), ids) })

/** Selects a node and moves the canvas there if it can't be seen. */
export function goTo(id: string) {
  select([id])
  lookAt([id])
}

/** The same, near enough to change something there. */
export function workOn(id: string) {
  select([id])
  approach(id)
  focusNode(id)
}

// --- the clipboard ---

let pasted = { text: '', times: 0 }

export const copied = (): string | null => {
  const ids = selection()
  return ids.length ? toText(graph(), ids) : null
}

export async function copy() {
  const text = copied()
  if (text) await navigator.clipboard.writeText(text)
}

/** True if the text was a workflow. */
export function paste(text: string, { at, keepWires = false }: { at?: Point; keepWires?: boolean } = {}): boolean {
  const found = fromText(text)
  if (!found) return false
  pasted = { text, times: pasted.text === text ? pasted.times + 1 : 0 }
  const { x, y } = toCanvas(at ?? here())
  edit((old) => pasteInto(old, found, freePlace({ x, y }), keepWires))
  return true
}

export async function pasteFromClipboard(at?: Point) {
  const text = await navigator.clipboard.readText().catch(() => '')
  if (!paste(text, { at })) say('info', t('paste.nothing'))
}

export function duplicate(ids = selection()) {
  if (!ids.length) return
  const chosen = graph().nodes.filter((node) => ids.includes(node.id))
  const { x, y } = boundsOf(chosen)
  const found = fromText(toText(graph(), ids))
  if (found) edit((old) => pasteInto(old, found, freePlace({ x: x + STEP, y: y + STEP }), true))
}

// --- running ---

/** A field that is being edited gives its value when it loses the focus. */
export function finishTyping() {
  const active = document.activeElement
  if (active instanceof HTMLElement && active.matches('input, textarea, select')) active.blur()
}

export async function start(options: RunOptions = {}) {
  finishTyping()
  await attempt(() => run(options))
}

/** Only the image in the viewer. */
export const tryItem = () => start({ only: useStatus.getState().item ?? undefined })

/** Stops the run that works now. */
export async function stopRun() {
  const working = useStatus.getState().runs.find((info) => info.state === 'running')
  const next = working ?? useStatus.getState().runs.filter(isOpen).at(-1)
  if (next) await attempt(() => stop(next.id))
}
