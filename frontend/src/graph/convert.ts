import type { Look, NodeUse, Workflow } from '../api/contracts.gen'
import { tidy } from './tidy'
import { EMPTY, type FlowNode, type Graph, isStep, wire } from './types'

/** Frames are behind everything, and notes in front of frames. */
const BEHIND = { frame: -2, note: -1 } as const

export function toGraph(workflow: Workflow): Graph {
  const frames = (workflow.groups ?? []).map(
    ({ title, ui = {} }, index): FlowNode => ({
      id: `frame:${index + 1}`,
      type: 'frame',
      data: { title, colour: ui.colour ?? null },
      ...place(ui, 480, 320),
      zIndex: BEHIND.frame,
    }),
  )
  const notes = (workflow.notes ?? []).map(
    ({ text, ui = {} }, index): FlowNode => ({
      id: `note:${index + 1}`,
      type: 'note',
      data: { text, colour: ui.colour ?? null },
      ...place(ui, 260, 140),
      zIndex: BEHIND.note,
    }),
  )
  const steps = Object.entries(workflow.nodes ?? {}).map(([id, use]): FlowNode => {
    const { ui = {} } = use
    return {
      id,
      type: 'step',
      data: {
        type: use.type,
        version: use.version,
        params: use.params ?? {},
        mode: use.mode ?? 'run',
        title: use.title ?? null,
        collapsed: ui.collapsed ?? false,
        colour: ui.colour ?? null,
      },
      position: { x: ui.x ?? 0, y: ui.y ?? 0 },
      ...(ui.width ? { width: ui.width } : {}),
    }
  })
  const graph = {
    ...EMPTY,
    name: workflow.name ?? '',
    description: workflow.description ?? '',
    requires: workflow.requires ?? {},
    python_nodes: workflow.python_nodes ?? {},
    nodes: [...frames, ...notes, ...steps],
    wires: (workflow.wires ?? []).map(({ from, to }) =>
      wire({ node: from[0], port: from[1] }, { node: to[0], port: to[1] }),
    ),
  }
  // Whoever writes a workflow by hand or with a program needn't say where the nodes are.
  const [first, ...others] = steps.map(({ position }) => position)
  const together = others.length > 0 && others.every((at) => at.x === first?.x && at.y === first.y)
  return together ? tidy(graph) : graph
}

export function toWorkflow(graph: Graph): Workflow {
  const nodes: Record<string, NodeUse> = {}
  const groups = []
  const notes = []
  for (const node of graph.nodes) {
    if (isStep(node)) {
      const { type, version, params, mode, title, collapsed, colour } = node.data
      nodes[node.id] = {
        type,
        version,
        ...(Object.keys(params).length ? { params } : {}),
        ...(mode === 'run' ? {} : { mode }),
        ...(title ? { title } : {}),
        ui: { ...look(node, colour), ...(collapsed ? { collapsed } : {}) },
      }
    } else if (node.type === 'note') {
      notes.push({ text: node.data.text, ui: look(node, node.data.colour) })
    } else {
      groups.push({ title: node.data.title, ui: look(node, node.data.colour) })
    }
  }
  const { name, description, requires, python_nodes } = graph
  return {
    nodoscope: 1,
    name,
    ...(description ? { description } : {}),
    ...(Object.keys(requires).length ? { requires } : {}),
    nodes,
    wires: wiresOf(graph),
    ...(groups.length ? { groups } : {}),
    ...(notes.length ? { notes } : {}),
    ...(Object.keys(python_nodes).length ? { python_nodes } : {}),
  }
}

/** Only what can change a result or a message. If this stays the same, nothing has to be checked again. */
export function withoutLooks(graph: Graph): Workflow {
  const { nodes = {}, wires, python_nodes } = toWorkflow(graph)
  const bare = Object.entries(nodes).map(([id, { ui: _, ...use }]) => [id, use])
  return { nodoscope: 1, nodes: Object.fromEntries(bare), wires, ...(python_nodes ? { python_nodes } : {}) }
}

function wiresOf(graph: Graph) {
  return graph.wires.map((each): { from: [string, string]; to: [string, string] } => ({
    from: [each.source, each.sourceHandle ?? ''],
    to: [each.target, each.targetHandle ?? ''],
  }))
}

function place(ui: Look, width: number, height: number) {
  return { position: { x: ui.x ?? 0, y: ui.y ?? 0 }, width: ui.width ?? width, height: ui.height ?? height }
}

function look(node: FlowNode, colour: string | null): Look {
  return {
    x: Math.round(node.position.x),
    y: Math.round(node.position.y),
    ...(node.width ? { width: Math.round(node.width) } : {}),
    ...(node.height ? { height: Math.round(node.height) } : {}),
    ...(colour ? { colour } : {}),
  }
}
