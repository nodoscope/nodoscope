import {
  type AriaLabelConfig,
  Background,
  BackgroundVariant,
  type Connection,
  ConnectionLineType,
  type FinalConnectionState,
  MiniMap,
  Panel,
  ReactFlow,
  SelectionMode,
  useViewportStore,
} from '@xyflow/react'
import {
  type CSSProperties,
  type DragEvent,
  type FocusEvent,
  type KeyboardEvent,
  type MouseEvent,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
} from 'react'
import { connect, portFor, whyNot } from '../graph/connect'
import { onlySelect } from '../graph/edit'
import { boundsOf, neighbourOf } from '../graph/places'
import type { FlowNode, FlowWire, Port } from '../graph/types'
import { t } from '../i18n'
import { CanvasTools } from '../panels/CanvasTools'
import { addAt, openSearch, removeWire, select, selection } from '../store/actions'
import { useFlow } from '../store/flow'
import { catalog, useLibrary } from '../store/library'
import { useScreen } from '../store/screen'
import { press } from '../store/shortcuts'
import { lightOf, useStatus } from '../store/status'
import { usesKeys } from '../ui/focus'
import { typeColour, warnedOf } from '../ui/icons'
import { openMenu } from '../ui/Menu'
import { Frame, Sticky, WireLine } from './Extras'
import { MAC, matches } from './keys'
import { nodeMenu, paneMenu, wireMenu } from './menus'
import { NodeCard } from './NodeCard'
import { hidesPorts, nameSize } from './names'
import {
  approach,
  arrive,
  focusCanvas,
  focusNode,
  leaveGone,
  moved,
  resized,
  reveal,
  setFlow,
  setPointer,
  wasAt,
} from './view'
import { dropWire, takeWire, useWiring } from './wiring'

const NODES = { step: NodeCard, note: Sticky, frame: Frame }
const WIRES = { default: WireLine }
const NO_FRAME: CSSProperties = { pointerEvents: 'none' }
const MODIFIERS = ['Control', 'Meta', 'Shift'] // with any of them, a click adds to the selection and a drag draws a box
const MANY = 60 // nodes. From here on, only those in sight are drawn
export const DRAGGED = 'application/x-nodoscope-node'

/** What React Flow says to people who can't see the canvas. */
const SPOKEN: Partial<AriaLabelConfig> = {
  'node.a11yDescription.default': t('canvas.how'),
  'node.a11yDescription.ariaLiveMessage': ({ x, y }) => t('canvas.moved', { x, y }),
  'edge.a11yDescription.default': t('wire.label'),
}

const portsOf = ({ source, sourceHandle, target, targetHandle }: Connection | FlowWire): [Port, Port] => [
  { node: source, port: sourceHandle ?? '' },
  { node: target, port: targetHandle ?? '' },
]

const allowed = (each: Connection | FlowWire): boolean =>
  whyNot(catalog(), useFlow.getState().graph, ...portsOf(each)) === null

const point = (event: globalThis.MouseEvent | TouchEvent) => {
  const { clientX: x, clientY: y } =
    'changedTouches' in event ? (event.changedTouches[0] ?? { clientX: 0, clientY: 0 }) : event
  return { x, y }
}

/** The wire was let go of. On a node, it finds its port by itself. On the empty canvas, the search opens. */
function letGo(event: globalThis.MouseEvent | TouchEvent, state: FinalConnectionState) {
  const { end } = useWiring.getState()
  dropWire()
  if (!end || state.isValid || !state.fromHandle) return
  const at = point(event)
  const under = document.elementFromPoint(at.x, at.y)
  const node = under?.closest<HTMLElement>('.react-flow__node-step')?.dataset.id
  const { graph, edit } = useFlow.getState()
  if (node && node !== end.node) {
    const port = portFor(catalog(), graph, end, end.side, node)
    const [from, to] = end.side === 'output' ? [end, port] : [port, end]
    if (from && to) edit((old) => connect(catalog(), old, from, to))
  } else if (!node && under?.closest('.react-flow')) openSearch({ at, end })
}

/** Whoever goes through the canvas with the keyboard sees the node that has the focus, and can read its fields. */
function follow({ target }: FocusEvent) {
  const node = target.closest<HTMLElement>('.react-flow__node')
  if (!node?.dataset.id) return
  wasAt(node.dataset.id)
  if (!usesKeys()) return
  // At once, because the next key may come before a soft movement has ended.
  if (node === target) reveal(node.dataset.id, false)
  else approach(node.dataset.id, false)
}

/** Everywhere else, the browser does this with Shift+F10. On a Mac it has no key for it. */
function openItsMenu(target: HTMLElement) {
  const { left, top, width, height } = target.getBoundingClientRect()
  const middle = { clientX: left + width / 2, clientY: top + height / 2 }
  target.dispatchEvent(new window.MouseEvent('contextmenu', { bubbles: true, cancelable: true, ...middle }))
}

/**
 * The arrow keys go from node to node. Once a node is selected, React Flow moves it with them, until Escape. Whenever
 * React Flow would take a node out of the selection, it would take the focus away too, so that is done here.
 */
function travel(event: KeyboardEvent) {
  const target = event.target as HTMLElement
  if (target.matches('input, select, textarea')) return
  if (MAC && matches(event, 'Shift+F10')) {
    event.preventDefault()
    openItsMenu(target)
    return
  }
  const node = target.closest<HTMLElement>('.react-flow__node')
  if (!node) return
  const id = node.dataset.id ?? ''
  const [held, chosen] = [event.ctrlKey || event.metaKey, node.matches('.selected')]
  const changes = target === node && !event.altKey
  if (event.key === 'Enter' && held) {
    event.stopPropagation() // React Flow would take it for a click with Ctrl
    press(event.nativeEvent)
  } else if (changes && [' ', 'Enter'].includes(event.key) && (held || event.shiftKey)) {
    event.stopPropagation()
    event.preventDefault()
    select(chosen ? selection().filter((each) => each !== id) : [...selection(), id])
  } else if (changes && event.key === 'Escape' && chosen) {
    event.stopPropagation()
    select([])
  } else if (changes && !held && !chosen) {
    const next = neighbourOf(useFlow.getState().graph.nodes, id, event.key)
    if (!next) return
    event.preventDefault()
    focusNode(next)
  }
}

const NO_WIRES: FlowWire[] = []
let pulled = false // an end of a wire was moved to another port

export function Canvas() {
  const { nodes, wires } = useFlow((flow) => flow.graph)
  const { applyNodes, applyWires, edit, opened } = useFlow.getState()
  const theme = useScreen((screen) => screen.theme)
  const minimap = useScreen((screen) => screen.minimap)
  const ready = useLibrary((library) => library.ready)
  const loose = useWiring((wiring) => wiring.end)

  // biome-ignore lint/correctness/useExhaustiveDependencies: another workflow is shown from the beginning
  useEffect(arrive, [opened, ready])
  // Before a dialog opens, which gives the focus back to what had it.
  // biome-ignore lint/correctness/useExhaustiveDependencies: with another workflow, the user goes on there
  useLayoutEffect(() => focusCanvas(), [opened])
  // The node with the focus may be gone. Then the keyboard goes on from here, and at once: the next key may be on its way.
  useLayoutEffect(() => leaveGone(nodes), [nodes])
  // A menu that closes gives the focus back to the node, and the browser takes it away again if that is gone.
  // biome-ignore lint/correctness/useExhaustiveDependencies: whenever nodes were added or removed
  useEffect(() => {
    const timer = setTimeout(() => document.activeElement === document.body && focusCanvas())
    return () => clearTimeout(timer)
  }, [nodes.length])
  useEffect(() => () => setFlow(null), [])

  const menuOfNode = useCallback((event: MouseEvent, node: FlowNode) => {
    event.preventDefault()
    if (!node.selected) useFlow.setState(({ graph }) => ({ graph: onlySelect(graph, [node.id]) }))
    openMenu({ x: event.clientX, y: event.clientY }, nodeMenu(node.selected ? selection() : [node.id]), t('node.more'))
  }, [])

  // Without the list of all nodes, a node has no settings and another size. If it was shown already, the workflow would be
  // brought into view too early, and with the wrong sizes.
  const dressed = useMemo(() => (ready ? nodes.map(dress) : []), [nodes, ready])
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: it only listens to what happens to the nodes in it
    <div
      className="size-full"
      onFocus={follow}
      onKeyDownCapture={travel}
      onPointerMove={(event) => setPointer({ x: event.clientX, y: event.clientY })}
      onPointerLeave={() => setPointer(null)}
      style={loose ? ({ '--xy-connectionline-stroke': typeColour(loose.type) } as CSSProperties) : undefined}
    >
      <ReactFlow
        nodes={dressed}
        edges={ready ? wires : NO_WIRES}
        nodeTypes={NODES}
        edgeTypes={WIRES}
        defaultEdgeOptions={{ className: 'wire' }}
        onNodesChange={applyNodes}
        onEdgesChange={applyWires}
        onInit={(instance) => {
          setFlow(instance)
          arrive()
        }}
        onMove={(event) => event && moved()} // without an event it wasn't the user
        aria-label={t('canvas.label')}
        ariaLabelConfig={SPOKEN}
        autoPanOnNodeFocus={false} // see follow()
        edgesFocusable={false} // the menu of a node has its wires
        forceColorMode={theme === 'system' ? undefined : theme}
        minZoom={0.1}
        maxZoom={2.5}
        onlyRenderVisibleElements={nodes.length > MANY}
        // connecting
        isValidConnection={allowed}
        connectionRadius={28}
        connectionLineType={ConnectionLineType.Bezier}
        connectionLineStyle={{ strokeWidth: 2.5 }}
        onConnectStart={(_, { nodeId, handleId, handleType }) =>
          nodeId && handleId && takeWire(nodeId, handleId, handleType === 'source' ? 'output' : 'input')
        }
        onConnect={(each) => edit((graph) => connect(catalog(), graph, ...portsOf(each)))}
        onConnectEnd={letGo}
        edgesReconnectable
        reconnectRadius={14}
        onReconnectStart={() => {
          pulled = false
        }}
        onReconnect={(old, each) => {
          pulled = true
          edit((graph) => connect(catalog(), graph, ...portsOf(each), old.id))
        }}
        onReconnectEnd={(_, old) => {
          dropWire()
          if (!pulled) removeWire(old.id) // pulled out and let go of anywhere else
        }}
        // selecting
        selectionKeyCode={MODIFIERS}
        multiSelectionKeyCode={MODIFIERS}
        selectionMode={SelectionMode.Partial}
        deleteKeyCode={null}
        elevateNodesOnSelect
        zoomOnDoubleClick={false}
        // menus
        onNodeClick={(event, { id }) => {
          // Without a key, a click on one of several selected nodes chooses that one.
          const adds = event.ctrlKey || event.metaKey || event.shiftKey
          if (!adds && selection().length > 1) select([id])
        }}
        onNodeContextMenu={menuOfNode}
        onSelectionContextMenu={(event) => {
          event.preventDefault()
          openMenu({ x: event.clientX, y: event.clientY }, nodeMenu(selection()), t('node.more'))
        }}
        onPaneContextMenu={(event) => {
          event.preventDefault()
          const at = { x: event.clientX, y: event.clientY }
          openMenu(at, paneMenu(at), t('canvas.label'))
        }}
        onEdgeContextMenu={(event, { id }) => {
          event.preventDefault()
          const at = { x: event.clientX, y: event.clientY }
          openMenu(at, wireMenu(id, at), t('wire.label'))
        }}
        onDoubleClick={(event) => {
          const pane = event.target instanceof Element && event.target.classList.contains('react-flow__pane')
          if (pane) openSearch({ at: { x: event.clientX, y: event.clientY } })
        }}
        // nodes from the list on the left
        onDragOver={(event: DragEvent) => {
          if (event.dataTransfer.types.includes(DRAGGED)) event.preventDefault()
        }}
        onDrop={(event: DragEvent) => {
          const info = catalog().byId.get(event.dataTransfer.getData(DRAGGED))
          if (!info) return
          event.preventDefault()
          addAt(info, { x: event.clientX, y: event.clientY })
        }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1.6} />
        <Follower />
        <Panel position="bottom-left">
          <CanvasTools />
        </Panel>
        {minimap && <Overview />}
      </ReactFlow>
    </div>
  )
}

/** Keeps the workflow in view when the canvas gets another size, and its names readable at every zoom. */
function Follower() {
  const mark = useRef<HTMLSpanElement>(null)
  const size = useViewportStore(({ width, height }) => `${width} ${height}`)
  const name = useViewportStore(({ transform }) => nameSize(transform[2]))
  const tiny = useViewportStore(({ transform }) => hidesPorts(transform[2]))
  // biome-ignore lint/correctness/useExhaustiveDependencies: whenever the size changes
  useLayoutEffect(resized, [size])
  useLayoutEffect(() => {
    // Not with React, which would have to look at every node again.
    const canvas = mark.current?.closest<HTMLElement>('.react-flow')
    canvas?.toggleAttribute('data-far', name !== null)
    canvas?.toggleAttribute('data-tiny', tiny)
    canvas?.style.setProperty('--name', `${name}px`)
  }, [name, tiny])
  return <span ref={mark} hidden />
}

const kept = new WeakMap<FlowNode, FlowNode>()

/**
 * What only the canvas needs. For people who can't see it, a node is called by its title and its state. The inside of a
 * frame lets everything through, so that the canvas can be moved and boxes can be drawn in it.
 */
function dress(node: FlowNode): FlowNode {
  const old = kept.get(node)
  if (old) return old
  const made = {
    ...node,
    domAttributes: { 'aria-labelledby': `title-${node.id} light-${node.id}` },
    ...(node.type === 'frame' ? { style: NO_FRAME } : {}),
  }
  kept.set(node, made)
  return made
}

/** While all nodes are in sight, the map would only cover some of them. */
function Overview() {
  const nodes = useFlow((flow) => flow.graph.nodes)
  const box = useMemo(() => (nodes.length ? boundsOf(nodes) : null), [nodes])
  const outside = useViewportStore(({ transform: [x, y, zoom], width, height }) => {
    if (!box) return false
    const [left, top] = [box.x * zoom + x, box.y * zoom + y]
    return left < 0 || top < 0 || left + box.width * zoom > width || top + box.height * zoom > height
  })
  return outside ? <SmallMap nodes={nodes} /> : null
}

/** It shows the state of every node, so it is drawn again whenever one changes. */
function SmallMap({ nodes }: { nodes: FlowNode[] }) {
  const states = useStatus((status) => nodes.map((node) => lightOf(status, node.id)?.state ?? '').join(' '))
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new function makes React Flow ask for the colours again
  const colour = useMemo(() => (node: FlowNode) => colourInMap(node), [states])
  return (
    <div className="contents" onPointerDown={moved} onWheel={moved}>
      <MiniMap<FlowNode>
        pannable
        zoomable
        ariaLabel={t('minimap')}
        style={{ width: 168, height: 112 }}
        nodeColor={colour}
        nodeBorderRadius={12}
        className="rounded-lg border border-line shadow-sm"
      />
    </div>
  )
}

const MAP_COLOURS = {
  done: 'var(--good)',
  cached: 'var(--good)',
  running: 'var(--run)',
  failed: 'var(--bad)',
  incomplete: 'var(--stale)',
  stale: 'color-mix(in oklab, var(--stale) 60%, var(--panel))',
} as Record<string, string>

function colourInMap(node: FlowNode): string {
  if (node.type === 'frame') return 'color-mix(in oklab, var(--faint) 20%, transparent)'
  if (node.type === 'note') return 'color-mix(in oklab, #d9b400 40%, var(--panel))'
  const light = lightOf(useStatus.getState(), node.id)
  return (warnedOf(light) ? 'var(--stale)' : MAP_COLOURS[light?.state ?? '']) ?? 'var(--faint)'
}
