import { type FlowNode, type FrameNode, isFrame, isStep, type Point, STEP_WIDTH, type StepNode } from './types'

// Where nodes are, and which of them are near each other.

const NEW_HEIGHT = 340 // that most nodes have, with a few settings and a preview, as long as it hasn't been drawn
const ROW_GAP = 40

export type Box = Point & { width: number; height: number }

export function boxOf(node: FlowNode): Box {
  return {
    ...node.position,
    width: node.width ?? node.measured?.width ?? STEP_WIDTH,
    height: node.height ?? node.measured?.height ?? NEW_HEIGHT,
  }
}

export function boundsOf(nodes: FlowNode[]): Box {
  const boxes = nodes.map(boxOf)
  const x = Math.min(...boxes.map((box) => box.x))
  const y = Math.min(...boxes.map((box) => box.y))
  return {
    x,
    y,
    width: Math.max(...boxes.map((box) => box.x + box.width)) - x,
    height: Math.max(...boxes.map((box) => box.y + box.height)) - y,
  }
}

/** What moves along when the user drags a frame: everything that is completely inside. */
export function insideOf(frame: FrameNode, nodes: FlowNode[]): string[] {
  const outer = boxOf(frame)
  return nodes
    .filter((node) => {
      if (node.id === frame.id) return false
      const box = boxOf(node)
      return (
        box.x >= outer.x &&
        box.y >= outer.y &&
        box.x + box.width <= outer.x + outer.width &&
        box.y + box.height <= outer.y + outer.height
      )
    })
    .map((node) => node.id)
}

/** The node that a new one at this place would cover, or that would cover it. */
export function inTheWay(nodes: FlowNode[], at: Point): FlowNode | undefined {
  return nodes.find((node) => {
    const { x, y, width, height } = boxOf(node)
    return !isFrame(node) && at.x < x + width && x < at.x + STEP_WIDTH && at.y < y + height && y < at.y + NEW_HEIGHT
  })
}

/** There, or below the nodes that a new one would cover. */
export function freeBelow(at: Point, nodes: FlowNode[]): Point {
  const place = { ...at }
  for (let other = inTheWay(nodes, place); other; other = inTheWay(nodes, place)) {
    const { y, height } = boxOf(other)
    place.y = y + height + ROW_GAP
  }
  return place
}

/** To the right of a node, where its results go, and below all that is there already. */
export function behind(node: FlowNode, nodes: FlowNode[], gap: number): Point {
  const { x, y, width } = boxOf(node)
  return freeBelow({ x: x + width + gap, y }, nodes)
}

/** The one at the top, if there are several. */
export const stepAt = (nodes: FlowNode[], at: Point): StepNode | undefined =>
  nodes.filter(isStep).findLast((node) => {
    const { x, y, width, height } = boxOf(node)
    return at.x >= x && at.x < x + width && at.y >= y && at.y < y + height
  })

/** As people read a workflow: from left to right, and in a column from top to bottom. */
export const inOrder = (nodes: FlowNode[]): StepNode[] =>
  nodes.filter(isStep).sort((a, b) => a.position.x - b.position.x || a.position.y - b.position.y)

export function nearest(nodes: FlowNode[], to: Point): StepNode | undefined {
  const far = ({ position }: FlowNode) => Math.hypot(position.x - to.x, position.y - to.y)
  return inOrder(nodes).sort((a, b) => far(a) - far(b))[0]
}

const WAYS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
}

/** The next node in the direction of an arrow key. One in the same row or column comes before a nearer one beside it. */
export function neighbourOf(nodes: FlowNode[], id: string, key: string): string | null {
  const [from, way] = [nodes.find((node) => node.id === id), WAYS[key]]
  if (!from || !way) return null
  const far = (node: FlowNode) => {
    const [x, y] = [node.position.x - from.position.x, node.position.y - from.position.y]
    const [ahead, beside] = [x * way[0] + y * way[1], Math.abs(x * way[1] + y * way[0])]
    return ahead > 0 ? ahead + 2 * beside : Number.POSITIVE_INFINITY
  }
  const others = nodes.filter((node) => node.id !== id && !isFrame(node) && Number.isFinite(far(node)))
  return others.sort((a, b) => far(a) - far(b))[0]?.id ?? null
}
