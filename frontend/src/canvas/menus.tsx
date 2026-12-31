import {
  AlignStartVertical,
  BoxSelect,
  Cable,
  CircleHelp,
  ClipboardPaste,
  Copy,
  CopyPlus,
  Eye,
  EyeOff,
  FoldVertical,
  Maximize,
  Pencil,
  Play,
  Plus,
  Redo2,
  Route,
  StickyNote,
  Trash2,
  Undo2,
} from 'lucide-react'
import { outputOf } from '../graph/catalog'
import { connect, infoOf, possibleFor } from '../graph/connect'
import { isStep, type Point, type Port, stepOf } from '../graph/types'
import { t } from '../i18n'
import {
  addFrame,
  addNote,
  collapse,
  copy,
  duplicate,
  openSearch,
  pasteFromClipboard,
  redo,
  removeSelected,
  removeWire,
  selectAll,
  setColour,
  setMode,
  start,
  tidy,
  undo,
} from '../store/actions'
import { useFlow } from '../store/flow'
import { catalog, titleOf } from '../store/library'
import { attempt, showAbout, watch } from '../store/screen'
import type { MenuEntry } from '../ui/Menu'
import { keysOf } from './keys'
import { rename } from './Title'
import { showNodes } from './view'

const COLOURS = ['red', 'orange', 'yellow', 'green', 'blue', 'purple'] as const

const colours = (ids: string[]): MenuEntry => ({
  show: (close) => (
    <div className="flex items-center gap-1.5 px-2 py-1.5">
      {[null, ...COLOURS].map((colour) => (
        <button
          key={colour ?? 'none'}
          type="button"
          role="menuitem"
          aria-label={colour ? t(`colour.${colour}`) : t('colour.none')}
          data-tip={colour ? t(`colour.${colour}`) : t('colour.none')}
          onClick={() => {
            setColour(colour, ids)
            close()
          }}
          className="size-5 rounded-full border border-line forced-color-adjust-none outline-none focus-visible:ring-2 focus-visible:ring-brand"
          style={{ background: colour ? `var(--tint-${colour})` : 'var(--card)' }}
        />
      ))}
    </div>
  ),
})

/** Everything that the inputs of a node can get. This makes and removes wires without the mouse. */
function inputsMenu(id: string): MenuEntry[] {
  const { graph, edit } = useFlow.getState()
  const inputs = infoOf(catalog(), graph, id)?.inputs ?? []
  const entry = (input: (typeof inputs)[0], from: Port): MenuEntry => {
    const [step, info] = [stepOf(graph, from.node), infoOf(catalog(), graph, from.node)]
    const name = step ? titleOf(step) : from.node
    const node = (info?.outputs.length ?? 0) > 1 ? `${name} (${outputOf(info, from.port)?.label})` : name
    const to = { node: id, port: input.name }
    const wire = graph.wires.find(
      (each) =>
        [each.source, each.sourceHandle, each.target, each.targetHandle].join() ===
        [from.node, from.port, id, input.name].join(),
    )
    return {
      label: t('connect.from', { input: input.label, node }),
      checked: !!wire,
      pick: () => (wire ? removeWire(wire.id) : edit((old) => connect(catalog(), old, from, to))),
    }
  }
  const groups = inputs
    .map((input) => possibleFor(catalog(), graph, { node: id, port: input.name }).map((from) => entry(input, from)))
    .filter((entries) => entries.length)
  if (!groups.length) return [{ label: t('connect.none'), disabled: true }]
  return groups.flatMap((entries, index) => (index ? (['line', ...entries] as MenuEntry[]) : entries))
}

/** For the nodes, notes and frames that are selected. */
export function nodeMenu(ids: string[]): MenuEntry[] {
  const chosen = useFlow.getState().graph.nodes.filter((node) => ids.includes(node.id))
  const steps = chosen.filter(isStep)
  const [one] = chosen.length === 1 ? chosen : []
  const all = (test: (node: (typeof steps)[0]) => boolean) => steps.length > 0 && steps.every(test)
  const step = one && isStep(one) ? one.id : undefined
  const info = step ? infoOf(catalog(), useFlow.getState().graph, step) : undefined
  return [
    ...(info ? [{ label: t('about'), icon: CircleHelp, keys: keysOf('about'), pick: () => showAbout(info.id) }] : []),
    ...(step
      ? ([
          { label: t('run.to'), icon: Play, pick: () => void start({ to: step }) },
          { label: t('viewer.show'), icon: Eye, pick: () => watch(step) },
          ...(info?.inputs.length ? [{ label: t('connect'), icon: Cable, more: () => inputsMenu(step) }] : []),
          'line',
        ] as MenuEntry[])
      : []),
    ...(one ? [{ label: t('rename'), icon: Pencil, keys: keysOf('rename'), pick: () => rename(one.id) }] : []),
    colours(ids),
    'line',
    { label: t('copy'), icon: Copy, keys: keysOf('copy'), pick: () => void attempt(copy) },
    { label: t('duplicate'), icon: CopyPlus, keys: keysOf('duplicate'), pick: () => duplicate(ids) },
    ...(steps.length
      ? ([
          { label: t('frame.around'), icon: BoxSelect, keys: keysOf('frame'), pick: () => addFrame() },
          ...(steps.length > 1 ? [{ label: t('tidy'), icon: AlignStartVertical, pick: tidy }] : []),
          'line',
          {
            label: t('mute'),
            icon: EyeOff,
            keys: keysOf('mute'),
            checked: all((node) => node.data.mode === 'mute'),
            pick: () => setMode('mute', ids),
          },
          {
            label: t('bypass'),
            icon: Route,
            keys: keysOf('bypass'),
            checked: all((node) => node.data.mode === 'bypass'),
            pick: () => setMode('bypass', ids),
          },
          {
            label: t('collapse'),
            icon: FoldVertical,
            keys: keysOf('collapse'),
            checked: all((node) => node.data.collapsed),
            pick: () => collapse(ids),
          },
        ] as MenuEntry[])
      : []),
    'line',
    { label: t('remove'), icon: Trash2, keys: keysOf('remove'), danger: true, pick: removeSelected },
  ]
}

export function paneMenu(at: Point): MenuEntry[] {
  const { past, future } = useFlow.getState()
  return [
    { label: t('node.add'), icon: Plus, keys: t('mouse.double'), pick: () => openSearch({ at }) },
    { label: t('note.add'), icon: StickyNote, pick: () => addNote(at) },
    { label: t('frame.add'), icon: BoxSelect, keys: keysOf('frame'), pick: () => addFrame(at) },
    'line',
    { label: t('paste'), icon: ClipboardPaste, keys: keysOf('paste'), pick: () => void pasteFromClipboard(at) },
    { label: t('select.all'), keys: keysOf('all'), pick: selectAll },
    { label: t('tidy'), icon: AlignStartVertical, disabled: !useFlow.getState().graph.nodes.some(isStep), pick: tidy },
    { label: t('fit'), icon: Maximize, keys: keysOf('fit'), pick: () => showNodes() },
    'line',
    { label: t('undo'), icon: Undo2, keys: keysOf('undo'), disabled: !past.length, pick: undo },
    { label: t('redo'), icon: Redo2, keys: keysOf('redo'), disabled: !future.length, pick: redo },
  ]
}

export const wireMenu = (id: string, at: Point): MenuEntry[] => [
  { label: t('wire.insert'), icon: Plus, pick: () => openSearch({ at, into: id }) },
  { label: t('wire.remove'), icon: Trash2, danger: true, pick: () => removeWire(id) },
]
