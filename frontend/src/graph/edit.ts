import type { JsonValue, NodeInfo } from '../api/contracts.gen'
import { type Catalog, freeName, inputOf } from './catalog'
import { boundsOf } from './places'
import { type FlowNode, type Graph, isFrame, isStep, type Mode, type Params, type Point, type StepNode } from './types'

// Every function returns a new graph and leaves the old one as it is. Undo depends on that.

const HEADER = 44 // height of a frame's title, so that it doesn't cover the nodes
const MARGIN = 24

export const namesOf = (graph: Graph): Set<string> => new Set(graph.nodes.map((node) => node.id))

export function onlySelect(graph: Graph, ids: Iterable<string>): Graph {
  const wanted = new Set(ids)
  return {
    ...graph,
    nodes: graph.nodes.map((node) =>
      !!node.selected === wanted.has(node.id) ? node : { ...node, selected: wanted.has(node.id) },
    ),
    wires: graph.wires.map((each) => (each.selected ? { ...each, selected: false } : each)),
  }
}

export const selectedIds = (graph: Graph): string[] =>
  graph.nodes.filter((node) => node.selected).map((node) => node.id)

// --- adding ---

export function newStep(graph: Graph, info: NodeInfo, position: Point, params: Params = {}): StepNode {
  return {
    id: freeName(info.id.split('.')[1] ?? info.id, namesOf(graph)),
    type: 'step',
    position: rounded(position),
    data: { type: info.id, version: info.version, params, mode: 'run', title: null, collapsed: false, colour: null },
  }
}

/** The new nodes are selected, and nothing else. */
export function add(graph: Graph, nodes: FlowNode[]): Graph {
  const ids = nodes.map((node) => node.id)
  const behind = nodes.filter((node) => !isStep(node))
  const front = nodes.filter(isStep)
  return onlySelect({ ...graph, nodes: [...behind, ...graph.nodes, ...front] }, ids)
}

export function newNote(graph: Graph, position: Point): FlowNode {
  return {
    id: freeId(graph, 'note'),
    type: 'note',
    position: rounded(position),
    data: { text: '', colour: null },
    width: 260,
    height: 140,
    zIndex: -1,
  }
}

/** Around the given nodes, or an empty one at `position`. */
export function newFrame(graph: Graph, title: string, ids: Iterable<string>, position: Point): FlowNode {
  const wanted = new Set(ids)
  const inside = graph.nodes.filter((node) => wanted.has(node.id) && !isFrame(node))
  return {
    id: freeId(graph, 'frame'),
    type: 'frame',
    data: { title, colour: null },
    ...frameAround(inside, position),
    zIndex: -2,
  }
}

/** Place and size of a frame around these nodes, or of an empty one. */
export function frameAround(inside: FlowNode[], position: Point = { x: 0, y: 0 }) {
  const box = inside.length ? boundsOf(inside) : { ...position, width: 400, height: 200 }
  return {
    position: rounded({ x: box.x - MARGIN, y: box.y - MARGIN - HEADER }),
    width: Math.round(box.width + 2 * MARGIN),
    height: Math.round(box.height + 2 * MARGIN + HEADER),
  }
}

/** Notes and frames have no names in a file. The colon keeps them apart from the names of nodes. */
export function freeId(graph: Graph, kind: 'note' | 'frame', taken = namesOf(graph)): string {
  let number = 1
  while (taken.has(`${kind}:${number}`)) number += 1
  return `${kind}:${number}`
}

// --- changing ---

export function changeSteps(graph: Graph, ids: Iterable<string>, change: (data: StepNode['data']) => object): Graph {
  const wanted = new Set(ids)
  return {
    ...graph,
    nodes: graph.nodes.map((node) =>
      isStep(node) && wanted.has(node.id) ? { ...node, data: { ...node.data, ...change(node.data) } } : node,
    ),
  }
}

/** A setting that has its default isn't written into the file. */
export function setParam(graph: Graph, id: string, info: NodeInfo | undefined, name: string, value: JsonValue): Graph {
  const param = info?.params.find((each) => each.name === name)
  const usual = param ? param.default : null
  return changeSteps(graph, [id], ({ params }) => {
    const { [name]: _, ...others } = params
    return { params: (param || info) && same(value, usual) ? others : { ...others, [name]: value } }
  })
}

const same = (a: JsonValue, b: JsonValue): boolean => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

/** Mute or bypass the nodes. If all of them are that already, they run again. */
export function toggleMode(graph: Graph, ids: string[], mode: Exclude<Mode, 'run'>): Graph {
  const steps = graph.nodes.filter((node) => ids.includes(node.id)).filter(isStep)
  const next = steps.every((node) => node.data.mode === mode) ? 'run' : mode
  return changeSteps(graph, ids, () => ({ mode: next }))
}

export function toggleCollapsed(graph: Graph, ids: string[]): Graph {
  const steps = graph.nodes.filter((node) => ids.includes(node.id)).filter(isStep)
  const collapsed = !steps.every((node) => node.data.collapsed)
  return changeSteps(graph, ids, () => ({ collapsed }))
}

export function setColour(graph: Graph, ids: string[], colour: string | null): Graph {
  return {
    ...graph,
    nodes: graph.nodes.map((node) =>
      ids.includes(node.id) ? ({ ...node, data: { ...node.data, colour } } as FlowNode) : node,
    ),
  }
}

export function setText(graph: Graph, id: string, text: string): Graph {
  return {
    ...graph,
    nodes: graph.nodes.map((node): FlowNode => {
      if (node.id !== id) return node
      if (node.type === 'note') return { ...node, data: { ...node.data, text } }
      if (node.type === 'frame') return { ...node, data: { ...node.data, title: text } }
      return { ...node, data: { ...node.data, title: text.trim() || null } }
    }),
  }
}

export function remove(graph: Graph, nodes: Iterable<string>, wires: Iterable<string> = []): Graph {
  const [gone, cut] = [new Set(nodes), new Set(wires)]
  return {
    ...graph,
    nodes: graph.nodes.filter((node) => !gone.has(node.id)),
    wires: graph.wires.filter((each) => !cut.has(each.id) && !gone.has(each.source) && !gone.has(each.target)),
  }
}

/** Wires to ports that a node doesn't have, for example after the node was updated. */
export function looseWires(graph: Graph, catalog: Catalog): string[] {
  const types = new Map(graph.nodes.filter(isStep).map((node) => [node.id, node.data.type]))
  return graph.wires
    .filter(({ source, target, sourceHandle, targetHandle }) => {
      const [start, end] = [catalog.byId.get(types.get(source) ?? ''), catalog.byId.get(types.get(target) ?? '')]
      const noOutput = start && !start.outputs.some((port) => port.name === sourceHandle)
      return noOutput || (end && !inputOf(end, targetHandle ?? ''))
    })
    .map((each) => each.id)
}

const rounded = ({ x, y }: Point): Point => ({ x: Math.round(x), y: Math.round(y) })
