import type { Catalog } from './catalog'
import { inOrder } from './places'
import { type Graph, isNote, type StepNode } from './types'

// The notes of a workflow, as a guide to read beside it. Whoever makes a workflow writes them on the canvas, where
// nobody can read them from far away.

/** Some words. `node`: the one that they are the name of */
export type Piece = { text: string; node?: string }
/** What follows the other: a paragraph, or steps with their numbers */
export type Block = { pieces: Piece[] } | { steps: { number: number; pieces: Piece[] }[] }
export type Section = { note: string; blocks: Block[] }

const STEP = /^(\d{1,3})[.)]\s+(.*)$/
const QUOTED = /(["“][^"“”]+["”])/

/** In the order in which people read the canvas: from top to bottom. */
export function guideOf(catalog: Catalog, graph: Graph): Section[] {
  const names = namesIn(catalog, graph)
  return graph.nodes
    .filter(isNote)
    .sort((a, b) => a.position.y - b.position.y || a.position.x - b.position.x)
    .map(({ id, data }) => ({ note: id, blocks: blocksOf(data.text, names) }))
    .filter(({ blocks }) => blocks.length)
}

/** Which node is meant by a name. The one that the user gave to a node counts before the usual name of another one. */
function namesIn(catalog: Catalog, graph: Graph): Map<string, string> {
  const steps = inOrder(graph.nodes)
  const names = new Map<string, string>()
  for (const nameOf of [titleOf, ({ data }: StepNode) => catalog.byId.get(data.type)?.name]) {
    for (const step of steps) {
      const name = nameOf(step)?.toLowerCase()
      if (name && !names.has(name)) names.set(name, step.id)
    }
  }
  return names
}

const titleOf = ({ data }: StepNode) => data.title

function blocksOf(text: string, names: Map<string, string>): Block[] {
  const blocks: Block[] = []
  for (const line of text.split('\n').map((each) => each.trim())) {
    if (!line) continue
    const [, number, rest] = line.match(STEP) ?? []
    const last = blocks.at(-1)
    if (!number) blocks.push({ pieces: piecesOf(line, names) })
    else {
      const step = { number: Number(number), pieces: piecesOf(rest ?? '', names) }
      if (last && 'steps' in last) last.steps.push(step)
      else blocks.push({ steps: [step] })
    }
  }
  return blocks
}

/** What stands in quotes and isn't the name of a node keeps them: a button, a setting or a choice. */
function piecesOf(text: string, names: Map<string, string>): Piece[] {
  return text
    .split(QUOTED)
    .filter(Boolean)
    .map((part) => {
      const name = QUOTED.test(part) ? part.slice(1, -1) : ''
      const node = names.get(name.toLowerCase())
      return node ? { text: name, node } : { text: part }
    })
}
