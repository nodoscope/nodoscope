import type { Workflow } from '../api/contracts.gen'
import { freeName } from './catalog'
import { toGraph, toWorkflow } from './convert'
import { add, freeId, namesOf } from './edit'
import { boundsOf } from './places'
import { type FlowNode, type Graph, isStep, type Point, wire } from './types'

/**
 * The selected nodes as text, in the format of a workflow file. So a workflow can be pasted from a file, a chat or
 * another window. Wires from nodes that aren't selected are part of it, for "paste with wires".
 */
export function toText(graph: Graph, ids: Iterable<string>): string {
  const wanted = new Set(ids)
  const part = {
    ...graph,
    name: '',
    description: '',
    nodes: graph.nodes.filter((node) => wanted.has(node.id)),
    wires: graph.wires.filter((each) => wanted.has(each.target)),
  }
  return JSON.stringify(toWorkflow(part), null, 2)
}

/** The workflow in a text, or null if there is none. The server looks at it more closely before it runs. */
export function fromText(text: string): Workflow | null {
  if (!text.trimStart().startsWith('{')) return null
  try {
    const data: unknown = JSON.parse(text)
    const flow = data as Workflow
    if (!data || typeof data !== 'object' || flow.nodoscope !== 1) return null
    const whole = Object.values(flow.nodes ?? {}).every((use) => typeof use?.type === 'string')
    return whole && Array.isArray(flow.wires ?? []) ? flow : null
  } catch {
    return null
  }
}

/** Puts a copy into the graph, with its upper left corner at `at`. */
export function paste(graph: Graph, workflow: Workflow, at: Point, keepWires = false): Graph {
  const part = toGraph(workflow)
  if (!part.nodes.length) return graph
  const corner = boundsOf(part.nodes)
  const taken = namesOf(graph)
  const names = new Map<string, string>()
  for (const node of part.nodes) {
    const name = node.type === 'step' ? freeName(node.id, taken) : freeId(graph, node.type, taken)
    taken.add(name)
    names.set(node.id, name)
  }
  const nodes = part.nodes.map(
    (node) =>
      ({
        ...node,
        id: names.get(node.id),
        position: {
          x: Math.round(node.position.x - corner.x + at.x),
          y: Math.round(node.position.y - corner.y + at.y),
        },
      }) as FlowNode,
  )
  const known = new Set(graph.nodes.filter(isStep).map((node) => node.id))
  const wires = part.wires.flatMap(({ source, sourceHandle, target, targetHandle }) => {
    const start = names.get(source) ?? (keepWires && known.has(source) ? source : undefined)
    const end = names.get(target)
    if (!start || !end) return []
    return [wire({ node: start, port: sourceHandle ?? '' }, { node: end, port: targetHandle ?? '' })]
  })
  const python_nodes = { ...part.python_nodes, ...graph.python_nodes }
  return add({ ...graph, python_nodes, wires: [...graph.wires, ...wires] }, nodes)
}
