import { findShortcut, type ShortcutId } from '../canvas/keys'
import { rename } from '../canvas/Title'
import { entrance, showNodes, zoomIn, zoomOut } from '../canvas/view'
import { goToPart, watchFocus } from '../ui/focus'
import { showAll, zoomBy } from '../viewer/looking'
import * as actions from './actions'
import { dropped, save } from './files'
import { neighbour } from './items'
import { openDialog, showAbout, togglePanel, toggleViewer, useScreen } from './screen'
import { toggleMeasuring, toggleOverlay, useChoices } from './viewer'

/** The keys for zooming belong to the picture while the user works in the viewer. */
const inViewer = () => !!document.activeElement?.closest('.viewer')

/** What the node does that has the focus in the list or on the canvas, or that the viewer shows. Once more: the way back. */
function explainNode() {
  const { panel, about } = useScreen.getState()
  const focus = document.activeElement
  if (about && focus?.closest('[data-part=panel]')) return showAbout(null)
  const listed = focus?.closest<HTMLElement>('[data-about]')?.dataset.about
  const node = inViewer() ? useChoices.getState().showing : actions.selection()[0]
  const type = listed ?? actions.typeOf(node) ?? null
  if (panel === 'nodes' && about === type) togglePanel('nodes')
  else showAbout(type)
}

function leaveFor(step: 1 | -1) {
  useScreen.setState({ adding: null })
  goToPart(step, entrance)
}

const DO: Partial<Record<ShortcutId, () => unknown>> = {
  run: () => actions.start(),
  try: actions.tryItem,
  stop: actions.stopRun,
  save,
  saveAs: () => openDialog({ name: 'save' }),
  open: () => openDialog({ name: 'open' }),
  undo: actions.undo,
  redo: actions.redo,
  duplicate: () => actions.duplicate(),
  all: actions.selectAll,
  remove: actions.removeSelected,
  add: () => actions.openSearch(),
  about: explainNode,
  rename: () => {
    const [first] = actions.selection()
    if (first) rename(first)
  },
  mute: () => actions.setMode('mute'),
  bypass: () => actions.setMode('bypass'),
  collapse: () => actions.collapse(),
  frame: () => actions.addFrame(),
  fit: () => (inViewer() ? showAll() : showNodes()),
  zoomIn: () => (inViewer() ? zoomBy(1) : zoomIn()),
  zoomOut: () => (inViewer() ? zoomBy(-1) : zoomOut()),
  nodes: () => togglePanel('nodes'),
  guide: () => togglePanel('guide'),
  runs: () => togglePanel('runs'),
  viewer: toggleViewer,
  overlay: toggleOverlay,
  measure: toggleMeasuring,
  minimap: () => useScreen.setState((screen) => ({ minimap: !screen.minimap })),
  before: () => neighbour(-1),
  next: () => neighbour(1),
  nextPart: () => leaveFor(1),
  partBefore: () => leaveFor(-1),
  help: () => openDialog({ name: 'help' }),
}

/** They change the nodes that are selected. While the user works in the viewer, nobody expects that. */
const ON_CANVAS: ShortcutId[] = ['duplicate', 'all', 'remove', 'rename', 'mute', 'bypass', 'collapse', 'frame']

const TYPES = 'input:not([type=range]):not([type=checkbox]), textarea, select, [contenteditable=true]'
const types = (target: EventTarget | null) => target instanceof Element && target.matches(TYPES)

/** What the user does with the keyboard is meant for the node that has the focus, also if others are selected. */
function selectFocused(target: EventTarget | null) {
  const node = target instanceof HTMLElement && target.matches('.react-flow__node:not(.selected)') && target.dataset.id
  if (node) actions.select([node])
}

let shifted = false // the last Ctrl+V had Shift too

/** Does what a shortcut stands for. */
export function press(event: KeyboardEvent) {
  shifted = event.shiftKey
  if (event.defaultPrevented || event.isComposing || document.querySelector('dialog[open], [role=menu]')) return
  const id = findShortcut(event, { typing: types(event.target), single: useScreen.getState().singleKeys })
  if (!id) return
  event.preventDefault() // Ctrl+S would save the page, and Ctrl+D would bookmark it
  if (ON_CANVAS.includes(id) && inViewer()) return
  if (id === 'about' || (ON_CANVAS.includes(id) && id !== 'all')) selectFocused(event.target)
  void DO[id]?.()
}

export function listenToKeys() {
  watchFocus()
  window.addEventListener('keydown', press)
}

/** Copy and paste go through the browser, which needs no permission for that. */
export function listenToClipboard() {
  const elsewhere = (event: Event) =>
    types(event.target) || document.querySelector('dialog[open]') !== null || !!getSelection()?.toString()

  const copy = (event: ClipboardEvent) => {
    if (elsewhere(event)) return false
    selectFocused(event.target)
    const text = actions.copied()
    if (!text) return false
    event.clipboardData?.setData('text/plain', text)
    event.preventDefault()
    return true
  }
  document.addEventListener('copy', copy)
  document.addEventListener('cut', (event) => {
    if (copy(event)) actions.removeSelected()
  })
  document.addEventListener('paste', (event) => {
    if (types(event.target) || document.querySelector('dialog[open]')) return
    const files = [...(event.clipboardData?.files ?? [])]
    const text = event.clipboardData?.getData('text/plain') ?? ''
    if (files.length) void dropped(files)
    else if (!actions.paste(text, { keepWires: shifted })) return
    event.preventDefault()
  })
}
