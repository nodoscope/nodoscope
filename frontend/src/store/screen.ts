import { create } from 'zustand'
import { explain } from '../api/ask'
import type { RunInfo, WireType } from '../api/contracts.gen'
import type { Point, Port } from '../graph/types'

// What is open on the screen. Nothing here belongs to the workflow.

export type Theme = 'system' | 'light' | 'dark'
export type Panel = 'nodes' | 'guide' | 'runs'

/** The search for a new node, at a point of the window. */
export type Adding = {
  at: Point
  /** The loose end of a wire that the new node should get */
  end?: Port & { side: 'output' | 'input'; type: WireType }
  /** A wire that the new node goes into */
  into?: string
  /** There is no pointer over the canvas, so the new node goes next to the selected one */
  beside?: boolean
}

export type Message = {
  id: number
  level: 'info' | 'good' | 'bad' | 'work'
  text: string
  hint: string
  action?: { label: string; run: () => void }
  about: string
  /** A mistake of Nodoscope. Whoever helps should hear of it */
  ours: boolean
}

export type DialogName =
  | { name: 'start' }
  | { name: 'open' }
  | { name: 'save' }
  | { name: 'results'; of?: RunInfo }
  | { name: 'help' }
  | { name: 'assistant' }
  /** `type`: the kind of node that this one becomes as soon as a file is chosen */
  | { name: 'files'; node: string; port: string; type?: string }
  /** For a node, or to look at them all. `chosen`: the one that is shown first */
  | { name: 'models'; node?: string; port?: string; chosen?: string }
  /** Its content is in store/wizard.ts */
  | { name: 'wizard' }

type Screen = {
  theme: Theme
  panel: Panel | null
  /** The kind of node that the panel with the nodes explains, instead of listing them all */
  about: string | null
  viewer: boolean
  viewerWidth: number
  /** How much of the viewer the picture takes, if there is a table below it */
  viewerShare: number
  /** The same for a table beside it */
  viewerSide: number
  minimap: boolean
  /** Keys such as N work without Ctrl. Whoever dictates text, or presses keys by mistake, can switch that off */
  singleKeys: boolean
  /** The templates are those for the user's own images, and not those with samples */
  own: boolean
  /** The node whose results the viewer shows */
  watched: string | null
  /** Not its results, but the image that the user draws on for this node */
  drawing: boolean
  adding: Adding | null
  dialog: DialogName | null
  messages: Message[]
}

const STORED = 'nodoscope.screen'
const KEPT = [
  'theme',
  'panel',
  'viewer',
  'viewerWidth',
  'viewerShare',
  'viewerSide',
  'minimap',
  'singleKeys',
  'own',
] as const

function remembered(): Partial<Screen> {
  try {
    const found = JSON.parse(localStorage.getItem(STORED) ?? '{}')
    return Object.fromEntries(KEPT.filter((name) => name in found).map((name) => [name, found[name]]))
  } catch {
    return {}
  }
}

export const useScreen = create<Screen>()(() => ({
  theme: 'system',
  panel: null,
  about: null,
  viewer: innerWidth >= 1200,
  viewerWidth: 440,
  viewerShare: 0.62,
  viewerSide: 0.62,
  minimap: true,
  singleKeys: true,
  own: false,
  watched: null,
  drawing: false,
  adding: null,
  dialog: null,
  messages: [],
  ...remembered(),
}))

useScreen.subscribe((now, old) => {
  if (KEPT.every((name) => now[name] === old[name])) return
  localStorage.setItem(STORED, JSON.stringify(Object.fromEntries(KEPT.map((name) => [name, now[name]]))))
})

export function applyTheme() {
  const { theme } = useScreen.getState()
  document.documentElement.style.colorScheme = theme === 'system' ? '' : theme
}

export const openDialog = (dialog: DialogName | null) => useScreen.setState({ dialog })

export const togglePanel = (panel: Panel) =>
  useScreen.setState((screen) => ({ panel: screen.panel === panel ? null : panel, about: null }))

/** Says what this kind of node does. Without one, the panel lists them all. */
export const showAbout = (type: string | null) => useScreen.setState({ panel: 'nodes', about: type })

export const toggleViewer = () => useScreen.setState((screen) => ({ viewer: !screen.viewer }))

/** Opens the viewer for a node. */
export const watch = (node: string | null) =>
  useScreen.setState((screen) => ({ watched: node, viewer: node ? true : screen.viewer, drawing: false }))

/** Opens the viewer for a setting that the user draws there. */
export const draw = (node: string) => useScreen.setState({ watched: node, viewer: true, drawing: true })

// --- messages ---

/** Milliseconds. What is being done just now stays until somebody says that it is over */
const STAY = { good: 4000, info: 6000, bad: 12000, work: null }
let number = 0

type More = {
  hint?: string
  action?: Message['action']
  /** A newer message about the same takes the place of the older one */
  about?: string
  ours?: boolean
}

export function say(
  level: Message['level'],
  text: string,
  { hint = '', action, about = text, ours = false }: More = {},
) {
  number += 1
  const message: Message = { id: number, level, text, hint, action, about, ours }
  useScreen.setState(({ messages }) => ({
    messages: [...messages.filter((old) => old.about !== about), message].slice(-4),
  }))
  const stay = STAY[level]
  if (stay !== null) setTimeout(() => dismiss(message.id), stay)
}

/** Takes back what was said about this. */
export const unsay = (about: string) =>
  useScreen.setState(({ messages }) => ({ messages: messages.filter((message) => message.about !== about) }))

export const dismiss = (id: number) =>
  useScreen.setState(({ messages }) => ({ messages: messages.filter((message) => message.id !== id) }))

/** Runs something that asks the server, and tells the user if it doesn't work. */
export async function attempt<T>(work: () => Promise<T>): Promise<T | undefined> {
  try {
    return await work()
  } catch (problem) {
    const { message, hint, code } = explain(problem)
    say('bad', message, { hint, ours: code === 'broken' })
    return undefined
  }
}
