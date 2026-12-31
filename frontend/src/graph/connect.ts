import type { NodeInfo, NodeState, WireType } from '../api/contracts.gen'
import { type Catalog, inputOf, outputOf } from './catalog'
import { inOrder } from './places'
import { type Graph, type Port, stepOf, wire } from './types'

export type Refused = 'unknown' | 'type' | 'loop'

export const infoOf = (catalog: Catalog, graph: Graph, id: string): NodeInfo | undefined =>
  catalog.byId.get(stepOf(graph, id)?.data.type ?? '')

export const fits = (catalog: Catalog, output: WireType, input: WireType): boolean =>
  catalog.accepts[input].includes(output)

/** Why this wire can't be, or null. If the input takes only one, the wire that is there gives way to the new one. */
export function whyNot(catalog: Catalog, graph: Graph, from: Port, to: Port): Refused | null {
  const output = outputOf(infoOf(catalog, graph, from.node), from.port)
  const input = inputOf(infoOf(catalog, graph, to.node), to.port)
  if (!output || !input) return 'unknown'
  if (!fits(catalog, output.type, input.type)) return 'type'
  return before(graph, from.node).has(to.node) ? 'loop' : null
}

/** Every output that this input can get. */
export const possibleFor = (catalog: Catalog, graph: Graph, to: Port): Port[] =>
  inOrder(graph.nodes)
    .flatMap(({ id }) => (infoOf(catalog, graph, id)?.outputs ?? []).map(({ name }) => ({ node: id, port: name })))
    .filter((from) => !whyNot(catalog, graph, from, to))

/**
 * The output that an input gets in the end, as on the server: a bypassed node hands on its first input of the same type.
 * So does one that only makes its input better, as long as somebody still has to draw or count for it (`lights`).
 */
export function originOf(
  catalog: Catalog,
  graph: Graph,
  to: Port,
  lights: Record<string, { state: NodeState }> = {},
): Port | null {
  const into = (node: string, port: string) =>
    graph.wires.find((each) => each.target === node && each.targetHandle === port)
  let found = into(to.node, to.port)
  // Not more steps than there are nodes, because a file from somebody else may have a circle.
  for (let left = graph.nodes.length; found && left > 0; left -= 1) {
    const { source, sourceHandle } = found
    const info = infoOf(catalog, graph, source)
    const waits = info?.passes && lights[source]?.state === 'open'
    if (stepOf(graph, source)?.data.mode !== 'bypass' && !waits) return { node: source, port: sourceHandle ?? '' }
    const type = outputOf(info, sourceHandle ?? '')?.type
    const inputs = info?.inputs.filter((each) => each.type === type) ?? []
    found = inputs.map(({ name }) => into(source, name)).find((each) => !!each)
  }
  return null
}

/** This node and all that it needs. */
export function before(graph: Graph, id: string): Set<string> {
  return reach(id, (each) => graph.wires.filter((one) => one.target === each).map((one) => one.source))
}

/** This node and all that need it. */
export function after(graph: Graph, id: string): Set<string> {
  return reach(id, (each) => graph.wires.filter((one) => one.source === each).map((one) => one.target))
}

function reach(start: string, next: (id: string) => string[]): Set<string> {
  const found = new Set([start])
  for (const id of found) for (const other of next(id)) found.add(other) // a set also visits what is added on the way
  return found
}

/**
 * An input has one wire at most, unless it takes several. Their order is that of the wires, so a wire that comes
 * `instead` of another one gets its place.
 */
export function connect(catalog: Catalog, graph: Graph, from: Port, to: Port, instead?: string): Graph {
  const one = wire(from, to)
  const several = inputOf(infoOf(catalog, graph, to.node), to.port)?.several
  const stays = (id: string, target: string, port?: string | null) =>
    several ? id === one.id || id !== instead : target !== to.node || port !== to.port
  const there = several && graph.wires.some(({ id }) => id === one.id)
  const wires = graph.wires.flatMap((each) => {
    if (each.id === instead && !there) return [one]
    return stays(each.id, each.target, each.targetHandle) ? [each] : []
  })
  return { ...graph, wires: there || wires.includes(one) ? wires : [...wires, one] }
}

/**
 * The port of `id` that a wire from `end` should go to when it is dropped on the node and not on a port.
 * An input that can take one more comes before one that has its wire.
 */
export function portFor(catalog: Catalog, graph: Graph, end: Port, side: 'output' | 'input', id: string): Port | null {
  const info = infoOf(catalog, graph, id)
  if (!info) return null
  if (side === 'input') {
    const output = info.outputs.find((port) => !whyNot(catalog, graph, { node: id, port: port.name }, end))
    return output ? { node: id, port: output.name } : null
  }
  const used = new Set(graph.wires.filter((each) => each.target === id).map((each) => each.targetHandle))
  const possible = info.inputs.filter((port) => !whyNot(catalog, graph, end, { node: id, port: port.name }))
  const input = possible.find((port) => port.several || !used.has(port.name)) ?? possible[0]
  return input ? { node: id, port: input.name } : null
}

/** The first port of a new node that fits. `side` says what the loose end of the wire is. */
export function matching(catalog: Catalog, info: NodeInfo, type: WireType, side: 'output' | 'input'): string | null {
  const port =
    side === 'output'
      ? info.inputs.find((each) => fits(catalog, type, each.type))
      : info.outputs.find((each) => fits(catalog, each.type, type))
  return port?.name ?? null
}
