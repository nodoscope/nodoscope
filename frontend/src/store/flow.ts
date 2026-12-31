import { type EdgeChangeset, NodeChangeset } from '@xyflow/react'
import { create } from 'zustand'
import type { JsonValue, OpenedWorkflow, Workflow } from '../api/contracts.gen'
import { toGraph, toWorkflow } from '../graph/convert'
import { insideOf } from '../graph/places'
import { EMPTY, type FlowNode, type FlowWire, type Graph, isFrame, isStep } from '../graph/types'

const MERGE_WITHIN = 1000 // milliseconds between two changes of the same setting that become one step
const MOST_STEPS = 200

/** Where the workflow came from and where it is saved. */
export type Place = {
  /** The file. null: not saved yet */
  path: string | null
  /** Where its relative paths start */
  folder: string | null
}

type FlowState = Place & {
  graph: Graph
  /** The template with sample images that this was at the beginning */
  template: string | null
  past: Graph[]
  future: Graph[]
  /** The workflow as text when it was opened or saved last. Any difference is a change that isn't saved */
  saved: string
  /** Counts how often another workflow was opened, so that the view can start again */
  opened: number

  /** Every change by the user goes through here. Changes with the same `merge` shortly after each other are one step. */
  edit: (change: (graph: Graph) => Graph, merge?: string) => void
  undo: () => void
  redo: () => void
  /** What React Flow reports: moves, sizes and selections. */
  applyNodes: (changes: NodeChangeset<FlowNode>) => void
  applyWires: (changes: EdgeChangeset<FlowWire>) => void

  open: (flow: OpenedWorkflow, unsaved?: boolean) => void
  /** `graph` is what was sent, and `flow` is what the server wrote: chosen files may have another path now. */
  savedAs: (flow: OpenedWorkflow, graph: Graph) => void
}

/** A move or a change of size that hasn't ended. */
type Move = { before: Graph; inside: Map<string, string[]> }

export const asText = (graph: Graph): string => JSON.stringify(toWorkflow(graph))

export const useFlow = create<FlowState>()((set, get) => {
  let last = { merge: '', at: 0 }
  let move: Move | null = null

  /** Makes `next` the graph, and `before` the one that undo goes back to. */
  function commit(before: Graph, next: Graph, merge = '') {
    const now = Date.now()
    const joined = merge !== '' && merge === last.merge && now - last.at < MERGE_WITHIN
    last = { merge, at: now }
    const { past } = get()
    set({ graph: next, future: [], past: joined ? past : [...past.slice(1 - MOST_STEPS), before] })
  }

  return {
    graph: EMPTY,
    template: null,
    past: [],
    future: [],
    path: null,
    folder: null,
    saved: asText(EMPTY),
    opened: 0,

    edit: (change, merge) => {
      const { graph } = get()
      const next = change(graph)
      if (next !== graph) commit(graph, next, merge)
    },

    undo: () => {
      const { past, graph, future } = get()
      const before = past.at(-1)
      if (!before) return
      last = { merge: '', at: 0 }
      set({ graph: before, past: past.slice(0, -1), future: [graph, ...future] })
    },

    redo: () => {
      const { past, graph, future } = get()
      const [next, ...later] = future
      if (!next) return
      last = { merge: '', at: 0 }
      set({ graph: next, past: [...past, graph], future: later })
    },

    applyNodes: (changes) => {
      const { graph } = get()
      const moves = changes.getByType('position')
      const sizes = changes.getByType('dimensions').filter((change) => change.resizing !== undefined)
      const going = moves.some((change) => change.dragging) || sizes.some((change) => change.resizing)
      if (going && !move) {
        const frames = graph.nodes.filter(isFrame).filter((frame) => moves.some((change) => change.id === frame.id))
        move = { before: graph, inside: new Map(frames.map((frame) => [frame.id, insideOf(frame, graph.nodes)])) }
      }
      const next = { ...graph, nodes: withInside(changes, graph, move).applyTo(graph.nodes) }
      if (going || !(moves.length || sizes.length)) {
        set({ graph: next })
        return
      }
      const before = move?.before
      move = null
      if (before) commit(before, next)
      else commit(graph, next, 'arrow keys')
    },

    applyWires: (changes) => {
      const { graph } = get()
      set({ graph: { ...graph, wires: changes.applyTo(graph.wires) } })
    },

    open: ({ workflow, path, folder }, unsaved = false) => {
      const graph = toGraph(workflow)
      last = { merge: '', at: 0 }
      move = null
      const saved = unsaved ? '' : asText(graph)
      set({ graph, template: null, past: [], future: [], path, folder, saved, opened: get().opened + 1 })
    },

    savedAs: ({ workflow, path, folder }, sent) => {
      const settle = moved(sent, workflow)
      const { graph, past, future } = get()
      const [now, saved] = [settle(graph), asText(settle({ ...sent, requires: workflow.requires ?? {} }))]
      const next = { ...now, requires: workflow.requires ?? {} }
      set({ graph: next, past: past.map(settle), future: future.map(settle), path, folder, saved })
    },
  }
})

/**
 * Paths start at the folder of the workflow, so they are written differently after it was saved somewhere else. That is
 * true for every step of undo as well. Returns a function that changes a graph.
 */
function moved(sent: Graph, written: Workflow): (graph: Graph) => Graph {
  const text = (value: JsonValue) => JSON.stringify(value)
  const changes = sent.nodes.filter(isStep).flatMap(({ id, data }) =>
    Object.entries(data.params).flatMap(([name, value]) => {
      const now = written.nodes?.[id]?.params?.[name]
      return now === undefined || text(now) === text(value) ? [] : [{ id, name, old: text(value), now }]
    }),
  )
  if (!changes.length) return (graph) => graph
  return (graph) => ({
    ...graph,
    nodes: graph.nodes.map((node) => {
      const mine = changes.filter(({ id, name, old }) => {
        return isStep(node) && node.id === id && text(node.data.params[name]) === old
      })
      if (!isStep(node) || !mine.length) return node
      const params = { ...node.data.params, ...Object.fromEntries(mine.map(({ name, now }) => [name, now])) }
      return { ...node, data: { ...node.data, params } }
    }),
  })
}

/** A frame takes the nodes inside it along, unless the user drags them as well. */
function withInside(changes: NodeChangeset<FlowNode>, graph: Graph, move: Move | null): NodeChangeset<FlowNode> {
  if (!move?.inside.size) return changes
  const moves = changes.getByType('position')
  const moved = new Set(moves.map((change) => change.id))
  const places = new Map(graph.nodes.map((node) => [node.id, node.position]))
  const all = new NodeChangeset<FlowNode>(changes.toArray())
  for (const { id, position, dragging } of moves) {
    const old = places.get(id)
    if (!old || !position) continue
    for (const other of move.inside.get(id) ?? []) {
      const place = places.get(other)
      if (!place || moved.has(other)) continue
      moved.add(other)
      const [x, y] = [place.x + position.x - old.x, place.y + position.y - old.y]
      all.add({ type: 'position', id: other, position: { x, y }, dragging })
    }
  }
  return all
}
