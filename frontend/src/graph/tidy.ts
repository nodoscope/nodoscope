import { frameAround } from './edit'
import { boxOf, insideOf } from './places'
import { type FlowWire, type Graph, isFrame, isStep, type Point, type StepNode } from './types'

// Puts nodes into columns, from where the data comes from to where it goes. For files that a person or a program wrote
// without places, and for everybody who wants order on the canvas.

const BETWEEN = { columns: 56, rows: 40 }
const LIKELY_HEIGHT = 440 // of a node that hasn't been drawn yet, with a picture in it

const heightOf = (node: StepNode): number => node.height ?? node.measured?.height ?? LIKELY_HEIGHT

/** Only the chosen nodes, or all if less than two are chosen. Their upper left corner stays where it is. */
export function tidy(graph: Graph, chosen: string[] = []): Graph {
  const steps = graph.nodes.filter(isStep)
  const some = steps.filter((node) => chosen.includes(node.id))
  const places = placesOf(some.length > 1 ? some : steps, graph.wires)
  const moved = graph.nodes.map((node) => ({ ...node, position: places.get(node.id) ?? node.position }))
  const nodes = moved.map((node) => {
    if (!isFrame(node)) return node
    const before = new Set(insideOf(node, graph.nodes))
    const inside = moved.filter((each) => isStep(each) && before.has(each.id))
    return inside.some((each) => places.has(each.id)) ? { ...node, ...frameAround(inside) } : node
  })
  return { ...graph, nodes }
}

function placesOf(steps: StepNode[], all: FlowWire[]): Map<string, Point> {
  const ids = new Set(steps.map((node) => node.id))
  const wires = all.filter(({ source, target }) => ids.has(source) && ids.has(target))
  const columns = columnsOf([...ids], wires)
  const places = new Map<string, Point>()
  const top = Math.min(...steps.map((node) => node.position.y))
  let x = Math.min(...steps.map((node) => node.position.x))
  for (let column = 0; places.size < steps.length; column += 1) {
    const here = steps.filter((node) => columns.get(node.id) === column)
    // A node stands beside the one that it gets its data from, so that the wires are short and straight.
    const beside = (node: StepNode) => {
      const from = wires.filter(({ target }) => target === node.id).map(({ source }) => places.get(source)?.y)
      return Math.min(...from.map((y) => y ?? Number.POSITIVE_INFINITY))
    }
    const rows = here.map((node) => ({ node, y: beside(node) })).sort((a, b) => (a.y === b.y ? 0 : a.y - b.y))
    let free = top
    for (const { node, y } of rows) {
      const place = { x, y: Number.isFinite(y) ? Math.max(free, y) : free }
      places.set(node.id, place)
      free = place.y + heightOf(node) + BETWEEN.rows
    }
    if (here.length) x += Math.max(...here.map((node) => boxOf(node).width)) + BETWEEN.columns
  }
  return places
}

/** Every node comes after all that it needs, and just before the first that needs it. */
function columnsOf(ids: string[], wires: FlowWire[]): Map<string, number> {
  const columns = depthsOf(ids, wires)
  const of = (id: string) => columns.get(id) ?? 0
  repeat(ids, () => {
    const far = ids.filter((id) => {
      const next = Math.min(...wires.filter(({ source }) => source === id).map(({ target }) => of(target)))
      const wide = Number.isFinite(next) && next - 1 > of(id)
      if (wide) columns.set(id, next - 1)
      return wide
    })
    return far.length > 0
  })
  return columns
}

/** How many nodes at least have to work before each of these can. */
export function depthsOf(ids: string[], wires: FlowWire[]): Map<string, number> {
  const depths = new Map(ids.map((id) => [id, 0]))
  const of = (id: string) => depths.get(id) ?? 0
  repeat(ids, () => {
    const early = wires.filter(({ source, target }) => of(target) <= of(source) && of(source) + 1 < ids.length)
    for (const { source, target } of early) depths.set(target, Math.max(of(target), of(source) + 1))
    return early.length > 0
  })
  return depths
}

/** A file from somebody else can have a loop. That ends here as well: there are no more rounds than nodes. */
function repeat(ids: string[], move: () => boolean): void {
  for (let round = 0; round < ids.length && move(); round += 1);
}
