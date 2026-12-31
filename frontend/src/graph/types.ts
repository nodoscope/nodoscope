import type { Edge, Node } from '@xyflow/react'
import type { JsonValue, NodeUse, PythonNode, Requires } from '../api/contracts.gen'

export type Mode = NonNullable<NodeUse['mode']>
export type Params = Record<string, JsonValue>

/** A node that does something. Notes and frames are "nodes" only for React Flow. */
export type StepNode = Node<
  {
    type: string
    version: string
    /** Settings that the user changed */
    params: Params
    mode: Mode
    title: string | null
    collapsed: boolean
    colour: string | null
  },
  'step'
>
export type NoteNode = Node<{ text: string; colour: string | null }, 'note'>
export type FrameNode = Node<{ title: string; colour: string | null }, 'frame'>
export type FlowNode = StepNode | NoteNode | FrameNode

/** From an output to an input. sourceHandle and targetHandle are the names of the ports. */
export type FlowWire = Edge

/** What the user edits, and what undo goes back to. Never changed in place. */
export type Graph = {
  name: string
  description: string
  nodes: FlowNode[]
  wires: FlowWire[]
  requires: Requires
  python_nodes: Record<string, PythonNode>
}

export type Point = { x: number; y: number }

/** One end of a wire. */
export type Port = { node: string; port: string }

export const EMPTY: Graph = { name: '', description: '', nodes: [], wires: [], requires: {}, python_nodes: {} }

/** Same as in index.css and in the size of a frame around nodes that aren't drawn yet. */
export const STEP_WIDTH = 264

export const isStep = (node: FlowNode): node is StepNode => node.type === 'step'
export const isFrame = (node: FlowNode): node is FrameNode => node.type === 'frame'
export const isNote = (node: FlowNode): node is NoteNode => node.type === 'note'

export function stepOf(graph: Graph, id: string): StepNode | undefined {
  const node = graph.nodes.find((each) => each.id === id)
  return node && isStep(node) ? node : undefined
}

export function wire(from: Port, to: Port): FlowWire {
  return {
    id: `${from.node}.${from.port}→${to.node}.${to.port}`,
    source: from.node,
    sourceHandle: from.port,
    target: to.node,
    targetHandle: to.port,
  }
}
