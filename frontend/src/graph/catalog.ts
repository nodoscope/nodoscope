import type { Input, Library, NodeInfo, Output, Param, WireType } from '../api/contracts.gen'

/** The nodes that this server knows, ready to be looked up. */
export type Catalog = {
  categories: string[]
  nodes: NodeInfo[]
  byId: Map<string, NodeInfo>
  /** What can be connected to an input, by its type */
  accepts: Record<WireType, WireType[]>
}

export function toCatalog({ categories, nodes, accepts }: Omit<Library, 'manual'>): Catalog {
  return { categories, nodes, accepts, byId: new Map(nodes.map((info) => [info.id, info])) }
}

export const NOTHING: Catalog = toCatalog({
  categories: [],
  nodes: [],
  accepts: { Image: [], Labels: [], Objects: [], Regions: [], Table: [], Model: [], File: [] },
})

export const inputOf = (info: NodeInfo | undefined, name: string): Input | undefined =>
  info?.inputs.find((port) => port.name === name)

export const outputOf = (info: NodeInfo | undefined, name: string): Output | undefined =>
  info?.outputs.find((port) => port.name === name)

export const isDrawn = ({ kind }: Param): boolean => kind === 'areas' || kind === 'points'

/** The setting that the user draws on an image, if the node has one. */
export const drawnIn = (info: NodeInfo | undefined): Param | undefined => info?.params.find(isDrawn)

/** The first paragraph of the help says what a node does. */
export const summaryOf = (info: NodeInfo): string => (info.help.split('\n\n')[0] ?? '').replaceAll('\n', ' ')

/** Names such as "threshold" and "threshold_2". The command line uses them too: --set threshold.adjust=0.9 */
export function freeName(wanted: string, taken: ReadonlySet<string>): string {
  const base =
    wanted
      .replace(/[^A-Za-z0-9_-]+/g, '_')
      .replace(/_\d+$/, '')
      .slice(0, 34) || 'node' // a name has at most 40 characters
  if (!taken.has(base)) return base
  let number = 2
  while (taken.has(`${base}_${number}`)) number += 1
  return `${base}_${number}`
}
