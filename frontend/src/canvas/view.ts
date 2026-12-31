import type { ReactFlowInstance, Viewport } from '@xyflow/react'
import type { KeyboardEvent } from 'react'
import { inOrder, nearest } from '../graph/places'
import type { FlowNode, FlowWire, Point } from '../graph/types'
import { nameSize } from './names'

// The canvas as the user sees it, for actions that start outside of it: shortcuts, menus and panels.

type Flow = ReactFlowInstance<FlowNode, FlowWire>

/** The part of the canvas in sight. `whole`: all of the workflow, and it stays so until the user moves the canvas */
export type View = Viewport & { whole: boolean }

const PADDING = 48 // pixels around the workflow
const EDGE = 16 // pixels between a node and the edge of the canvas
const SOFT = { duration: 250 }

let flow: Flow | null = null
let pointer: Point | null = null
let earlier: View | null = null
let whole = false // see below
let corner: Point | null = null // of the canvas, in the window
let last: Point | null = null // of the node that had the focus last, which may be gone

export function setFlow(instance: Flow | null) {
  flow = instance
}

/** Where the pointer is, in the window. null: not over the canvas */
export function setPointer(at: Point | null) {
  pointer = at
}

const frame = (): DOMRect | undefined => document.querySelector('.react-flow')?.getBoundingClientRect()

/** From a point of the window to a point of the canvas. */
export const toCanvas = (at: Point): Point => flow?.screenToFlowPosition(at) ?? { x: 0, y: 0 }

export function middle(): Point {
  const box = frame()
  return box ? { x: box.x + box.width / 2, y: box.y + box.height / 2 } : { x: 0, y: 0 }
}

/** Where something new should appear, in the window. */
export const here = (): Point => pointer ?? middle()
export const hasPointer = () => pointer !== null

const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches
const softly = () => (still() ? {} : SOFT)

/** Without names: the whole workflow. */
export function showNodes(ids?: string[], soft = true) {
  whole = !ids
  const nodes = ids?.map((id) => ({ id }))
  void flow?.fitView({ padding: PADDING, maxZoom: 1, nodes, ...(soft ? softly() : {}) })
}

/** The user has moved the canvas. */
export function moved() {
  whole = false
}

/** The canvas has another size, because a panel was opened or the window was changed. */
export function resized() {
  const box = frame()
  if (!flow || !box) return
  const [x, y] = corner ? [corner.x - box.x, corner.y - box.y] : [0, 0]
  corner = { x: box.x, y: box.y }
  if (whole) {
    if (flow.getNodes().length) showNodes(undefined, false)
  } else if (x || y) {
    const view = flow.getViewport()
    void flow.setViewport({ ...view, x: view.x + x, y: view.y + y }) // nothing moves on the screen
  }
}

/** The part of the canvas that was in sight before the page was loaded again. */
export function returnTo(view: View | null) {
  earlier = view
}

/** Called when another workflow is on the screen, and again when its nodes have their full size. */
export function arrive() {
  last = null
  if (!earlier && flow?.getNodes().length) {
    showNodes(undefined, false)
    return
  }
  whole = earlier?.whole ?? false
  void flow?.setViewport(earlier ?? { x: 0, y: 0, zoom: 1 }) // the first node must stay where the user puts it
}

export function zoomIn() {
  moved()
  void flow?.zoomIn(softly())
}

export function zoomOut() {
  moved()
  void flow?.zoomOut(softly())
}

export function zoomTo(level: number) {
  moved()
  void flow?.zoomTo(level, softly())
}

export const viewport = (): View | null => flow && { ...flow.getViewport(), whole }

/** The place of a node in the window, and that of the canvas. */
function placeOf(id: string) {
  const [box, node] = [frame(), flow?.getInternalNode(id)]
  if (!flow || !box || !node) return null
  const { x, y } = flow.flowToScreenPosition(node.internals.positionAbsolute)
  const zoom = flow.getZoom()
  const [width, height] = [(node.measured.width ?? 0) * zoom, (node.measured.height ?? 0) * zoom]
  return { box, left: x, top: y, right: x + width, bottom: y + height }
}

/** Is any part of the node in sight? */
function inSight(id: string): boolean {
  const place = placeOf(id)
  if (!place) return true
  const { box, left, top, right, bottom } = place
  return right > box.left && left < box.right && bottom > box.top && top < box.bottom
}

/** Shows these nodes, if one of them is out of sight. */
export function lookAt(ids: string[]) {
  if (!ids.every(inSight)) showNodes(whole ? undefined : ids)
}

/** Where the canvas ends for something between these two sides: above the small map and the tools, if they are there. */
function floor(box: DOMRect, left: number, right: number): number {
  // Not their places in the window: to show what gets the focus, the browser scrolls the canvas and all that lies on it.
  const panels = [...document.querySelectorAll<HTMLElement>('.react-flow__panel.bottom')]
  const inTheWay = panels.filter(({ offsetLeft, offsetWidth }) => {
    const start = box.left + offsetLeft
    return start < right && start + offsetWidth > left
  })
  return Math.min(box.bottom, ...inTheWay.map(({ offsetTop }) => box.top + offsetTop))
}

/** Moves the canvas as far as it takes to see all of the node. The zoom stays, unless the whole workflow is in view. */
export function reveal(id: string, soft = true) {
  const place = placeOf(id)
  if (!flow || !place) return
  const { box, ...node } = place
  // How far a side is outside. A node that is larger than the canvas is shown from its beginning.
  const shift = (from: number, to: number, start: number, end: number) =>
    from < start + EDGE ? start + EDGE - from : Math.max(start + EDGE - from, Math.min(0, end - EDGE - to))
  const x = shift(node.left, node.right, box.left, box.right)
  const y = shift(node.top, node.bottom, box.top, floor(box, node.left + x, node.right + x))
  if (!x && !y) return
  if (whole) {
    showNodes(undefined, soft)
    return
  }
  const view = flow.getViewport()
  void flow.setViewport({ ...view, x: view.x + x, y: view.y + y }, soft ? softly() : {})
}

/** Shows a node large enough to work with it. */
export function approach(id: string, soft = true) {
  if (flow && nameSize(flow.getZoom()) !== null) showNodes([id], soft)
  else reveal(id, soft)
}

// --- the focus ---

const elementOf = (id: string) => document.querySelector<HTMLElement>(`.react-flow__node[data-id="${CSS.escape(id)}"]`)

/** Gives the focus to a node, as soon as it can have it: a new one is hidden until React Flow has measured it. */
export function focusNode(id: string, tries = 30) {
  const node = elementOf(id)
  if (node?.checkVisibility({ visibilityProperty: true })) node.focus({ preventScroll: true })
  else if (tries) {
    if (!node) reveal(id, false) // on a large canvas, only the nodes in sight are drawn
    requestAnimationFrame(() => focusNode(id, tries - 1))
  }
}

/** This node has the focus. */
export function wasAt(id: string) {
  last = flow?.getNode(id)?.position ?? null
}

/** Where the keyboard enters the canvas: at the selected node, near the one that it left, or at the first one. */
export function entrance(): HTMLElement | null {
  const nodes = flow?.getNodes() ?? []
  const start = nodes.find((node) => node.selected) ?? (last ? nearest(nodes, last) : inOrder(nodes)[0])
  return start ? elementOf(start.id) : null
}

export const focusCanvas = () => document.querySelector<HTMLElement>('main')?.focus({ preventScroll: true })

/** Before React Flow takes a node away that has the focus. */
export function leaveGone(nodes: FlowNode[]) {
  const id = document.activeElement?.closest<HTMLElement>('.react-flow__node')?.dataset.id
  if (id && !nodes.some((node) => node.id === id)) focusCanvas()
}

/** While the canvas itself has the focus, a key leads to its first node, and not to the frames behind it. */
export function enter(event: KeyboardEvent) {
  const start = entrance()
  if (event.target !== event.currentTarget || !start || event.shiftKey || !/^(Tab|Arrow\w+)$/.test(event.key)) return
  event.preventDefault()
  start.focus({ preventScroll: true })
}
