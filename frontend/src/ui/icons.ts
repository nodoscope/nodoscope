import {
  Ban,
  BrainCircuit,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleMinus,
  CircleX,
  Clock,
  EyeOff,
  File,
  Hand,
  Hexagon,
  Image,
  LoaderCircle,
  type LucideIcon,
  MapPinned,
  RefreshCw,
  Route,
  Shapes,
  Table2,
  TriangleAlert,
} from 'lucide-react'
import type { NodeChanged, NodeState, WireType } from '../api/contracts.gen'
import type { Mode } from '../graph/types'
import type { TextKey } from '../i18n'

// A colour never stands alone: every type and every state also has an icon.

export const TYPE_ICON: Record<WireType, LucideIcon> = {
  Image: Image,
  Labels: Shapes,
  Objects: Hexagon,
  Regions: MapPinned,
  Table: Table2,
  Model: BrainCircuit,
  File: File,
}

export const typeColour = (type: WireType): string => `var(--type-${type.toLowerCase()})`

/** The same, strong enough for thin lines on any background. */
export const typeInk = (type: WireType): string => `color-mix(in oklab, ${typeColour(type)} 70%, var(--ink))`

type StateLook = { icon: LucideIcon; colour: string; text: TextKey; spins?: boolean }

/** A node in such a state takes no part in a run. */
export const isIdle = (state: NodeState): boolean => state === 'muted' || state === 'open' || state === 'blocked'

const STATE_LOOK: Record<NodeState, StateLook> = {
  waiting: { icon: Clock, colour: 'text-faint', text: 'state.waiting' },
  running: { icon: LoaderCircle, colour: 'text-run', text: 'state.running', spins: true },
  done: { icon: CircleCheck, colour: 'text-good', text: 'state.done' },
  cached: { icon: CircleCheck, colour: 'text-good', text: 'state.cached' },
  failed: { icon: CircleX, colour: 'text-bad', text: 'state.failed' },
  skipped: { icon: CircleMinus, colour: 'text-faint', text: 'state.skipped' },
  incomplete: { icon: CircleAlert, colour: 'text-stale', text: 'state.incomplete' },
  muted: { icon: EyeOff, colour: 'text-faint', text: 'state.muted' },
  open: { icon: Hand, colour: 'text-brand', text: 'state.open' },
  blocked: { icon: Ban, colour: 'text-faint', text: 'state.blocked' },
  stale: { icon: RefreshCw, colour: 'text-stale', text: 'state.stale' },
}

const NO_STATE: StateLook = { icon: CircleDashed, colour: 'text-faint', text: 'state.unknown' }
const BYPASSED: StateLook = { icon: Route, colour: 'text-faint', text: 'state.bypassed' }
const WARNED: StateLook = { icon: TriangleAlert, colour: 'text-stale', text: 'state.warned' }

const hasResult = (state: NodeState): boolean => state === 'done' || state === 'cached'

/** About how many items the node says a warning. What it said before a change doesn't count any more. */
export const warnedOf = (light: NodeChanged | null | undefined): number =>
  light && hasResult(light.state) ? light.warned : 0

export const lookOfState = (state: NodeState, warned: boolean): StateLook =>
  warned && hasResult(state) ? WARNED : STATE_LOOK[state]

/** A node that is bypassed never runs, so it has no state. */
export const lookOf = (light: NodeChanged | null | undefined, mode: Mode): StateLook =>
  mode === 'bypass' ? BYPASSED : light ? lookOfState(light.state, light.warned > 0) : NO_STATE
