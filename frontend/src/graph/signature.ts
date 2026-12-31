import type { Catalog } from './catalog'
import { before } from './connect'
import { type Graph, isStep } from './types'

/**
 * A short text for each node that changes whenever its results may change: its settings, or anything before it.
 * It tells whether what a run says about a node still holds for the graph on the screen.
 */
export function signatures(catalog: Catalog, graph: Graph): Record<string, string> {
  const steps = new Map(graph.nodes.filter(isStep).map((node) => [node.id, node.data]))
  const incoming = new Map<string, string[][]>()
  for (const { source, sourceHandle, target, targetHandle } of graph.wires) {
    const wires = incoming.get(target) ?? []
    wires.push([targetHandle ?? '', source, sourceHandle ?? ''])
    incoming.set(target, wires)
  }
  /** What people call the workflow and the nodes. Only a node that tells how its inputs were made depends on that. */
  const names = (id: string, type: string) =>
    catalog.byId.get(type)?.story
      ? [graph.name, ...[...before(graph, id)].sort().map((each) => steps.get(each)?.title ?? '')]
      : []
  const found: Record<string, string> = {}
  const open = new Set<string>()
  const of = (id: string): string => {
    const known = found[id]
    if (known) return known
    const data = steps.get(id)
    if (!data || open.has(id)) return '?' // a node that doesn't exist, or a circle. Neither can run
    open.add(id)
    const wires = (incoming.get(id) ?? [])
      .map(([port = '', start, output]) => [port, `${of(start ?? '')}.${output}`] as const)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)) // the order of wires at the same input can matter
    open.delete(id)
    const params = Object.entries(data.params).sort(([a], [b]) => (a < b ? -1 : 1))
    const text = JSON.stringify([data.type, data.version, data.mode, params, wires, names(id, data.type)])
    found[id] = hash(text)
    return found[id]
  }
  for (const id of steps.keys()) of(id)
  return found
}

/** Two rounds of FNV-1a with different starts. Enough to tell the versions of one node apart. */
export function hash(text: string): string {
  let [a, b] = [0x811c9dc5, 0x01000193]
  for (let at = 0; at < text.length; at += 1) {
    const code = text.charCodeAt(at)
    a = Math.imul(a ^ code, 0x01000193)
    b = Math.imul(b ^ code, 0x5bd1e995) ^ (b >>> 13)
  }
  return (a >>> 0).toString(36) + (b >>> 0).toString(36)
}
