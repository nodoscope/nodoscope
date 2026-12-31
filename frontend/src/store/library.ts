import { create } from 'zustand'
import { ask } from '../api/ask'
import type { Library, NodeChanged, NodeInfo } from '../api/contracts.gen'
import { type Catalog, drawnIn, NOTHING, toCatalog } from '../graph/catalog'
import { infoOf } from '../graph/connect'
import { type Graph, type StepNode, stepOf } from '../graph/types'
import { useFlow } from './flow'

type Known = {
  catalog: Catalog
  /** Where the pages of the manual are, by their names. Empty if this server has no manual */
  manual: Library['manual']
  ready: boolean
}

/** The nodes that this server knows. */
export const useLibrary = create<Known>()(() => ({ catalog: NOTHING, manual: {}, ready: false }))

export async function loadLibrary() {
  const found = await ask<Library>('/api/nodes')
  useLibrary.setState({ catalog: toCatalog(found), manual: found.manual, ready: true })
}

export const catalog = (): Catalog => useLibrary.getState().catalog

export const useInfo = (type: string): NodeInfo | undefined => useLibrary((state) => state.catalog.byId.get(type))

/** What the user calls this node, or else what everybody calls it. */
export const titleOf = ({ data }: StepNode): string => data.title ?? catalog().byId.get(data.type)?.name ?? data.type

/** The first of these nodes for which somebody still has to draw something. */
export const toDraw = (graph: Graph, lights: Record<string, NodeChanged>, nodes: Iterable<string>) =>
  [...nodes].find((id) => lights[id]?.state === 'open' && drawnIn(infoOf(catalog(), graph, id)))

/** The same for a node on the canvas. Empty if there is no such node. */
export function useTitle(id: string | null): string {
  useLibrary((library) => library.ready) // it has the usual names
  return useFlow((flow) => {
    const step = id === null ? undefined : stepOf(flow.graph, id)
    return step ? titleOf(step) : ''
  })
}
