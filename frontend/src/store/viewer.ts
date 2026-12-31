import { create } from 'zustand'
import type { Look } from '../api/artifacts'
import { mostTelling } from '../graph/shown'
import { isStep } from '../graph/types'
import { useFlow } from './flow'
import { useLibrary } from './library'
import { useScreen } from './screen'
import { useStatus } from './status'

// What the user has chosen in the viewer. All of it is about looking: no result depends on it.

type Chosen = {
  /** The table that the row is in */
  id: string
  row: number
  /** Where it was clicked. The other side goes there */
  from: 'picture' | 'table'
}

type Choices = {
  /** The output that is shown, by node. Without one it is the first */
  ports: Record<string, string>
  /** The column that gives the colours, by node. An empty name means one colour for all */
  columns: Record<string, string>
  /** Groups of objects that are hidden, by their name */
  hidden: string[]
  /** Channel and brightness of images, by the node that they come from */
  looks: Record<string, Look>
  /** false: the image alone, without what was found in it */
  overlay: boolean
  measuring: boolean
  chosen: Chosen | null
  /** The viewer covers the whole page */
  full: boolean
  /** The node that the viewer shows now */
  showing: string | null
}

export const useChoices = create<Choices>()(() => ({
  ports: {},
  columns: {},
  hidden: [],
  looks: {},
  overlay: true,
  measuring: false,
  chosen: null,
  full: false,
  showing: null,
}))

const { setState: set } = useChoices

export const choosePort = (node: string, port: string) => set(({ ports }) => ({ ports: { ...ports, [node]: port } }))

export const chooseColumn = (node: string, column: string) =>
  set(({ columns }) => ({ columns: { ...columns, [node]: column }, hidden: [] }))

export const toggleGroup = (name: string) =>
  set(({ hidden }) => ({ hidden: hidden.includes(name) ? hidden.filter((each) => each !== name) : [...hidden, name] }))

export const showGroups = (names: string[]) =>
  set(({ hidden }) => ({ hidden: hidden.filter((each) => !names.includes(each)) }))

/** Only this group of all, or everything again if it is alone already. */
export const onlyGroup = (name: string, all: string[]) =>
  set(({ hidden }) => {
    const others = all.filter((each) => each !== name)
    const alone = !hidden.includes(name) && others.every((each) => hidden.includes(each))
    return { hidden: alone ? [] : others }
  })

/** null: back to what Nodoscope finds best for each image. */
export const setLook = (node: string, look: Look | null) =>
  set(({ looks: { [node]: _, ...others } }) => ({ looks: look ? { ...others, [node]: look } : others }))

export const toggleOverlay = () => set(({ overlay }) => ({ overlay: !overlay }))
export const toggleMeasuring = () => set(({ measuring }) => ({ measuring: !measuring }))
export const choose = (chosen: Chosen | null) => set({ chosen })

/** The node that the viewer shows: the chosen one, or else the one that says most. */
export function useWatched(): string | null {
  const graph = useFlow((flow) => flow.graph)
  const catalog = useLibrary((library) => library.catalog)
  const watched = useScreen((screen) => screen.watched)
  const known = useStatus((status) => status.shown)
  if (watched && graph.nodes.some((node) => node.id === watched && isStep(node))) return watched
  return mostTelling(catalog, graph, known)
}
