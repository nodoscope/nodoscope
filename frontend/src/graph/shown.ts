import type { ItemResult, Raster, ResultItem } from '../api/contracts.gen'
import type { Catalog } from './catalog'
import { inOrder } from './places'
import { depthsOf } from './tidy'
import type { Graph } from './types'

// What of a node's results can be seen, and on which image it is drawn.

type Results = Record<string, Pick<ItemResult, 'outputs'>>

/** An image and the node that it comes from. */
export type Below = { node: string; item: ResultItem }

/** The size of the image that this belongs to. */
export const sizeOf = (item: ResultItem): Raster | null => item.raster ?? item.rows?.raster ?? null

export const isPicture = (item: ResultItem): boolean =>
  item.type === 'File' ? /\.(png|jpe?g|tiff?|webp|bmp|gif)$/i.test(item.name) : item.raster !== null

export const isWebPage = (item: ResultItem): boolean => item.type === 'File' && /\.html?$/i.test(item.name)

/** The output that says most at a glance. A user can choose another one in the viewer. */
export function firstOutput(outputs: ItemResult['outputs']): { port: string; item: ResultItem } | null {
  for (const [port, [item]] of Object.entries(outputs)) if (item) return { port, item }
  return null
}

/**
 * The node whose result says most about the watched item: the last one with objects, or with numbers about several plots
 * that can be compared. Or else with labels or an image.
 */
export function mostTelling(catalog: Catalog, graph: Graph, shown: Results): string | null {
  const order = inOrder(graph.nodes)
  const ids = order.map(({ id }) => id)
  const depths = depthsOf(ids, graph.wires)
  const steps = order.sort((a, b) => (depths.get(a.id) ?? 0) - (depths.get(b.id) ?? 0)).reverse()
  for (const type of ['Objects', 'Labels', 'Image']) {
    const found = steps.find(({ id, data }) => {
      const info = catalog.byId.get(data.type)
      const [first] = info?.outputs ?? []
      const [item] = shown[id]?.outputs[first?.name ?? ''] ?? []
      const plots = first?.type === 'Regions' && info?.category !== 'Input' && (item?.rows?.count ?? 0) > 1
      return item && (first?.type === type || (type === 'Objects' && plots))
    })
    if (found) return found.id
  }
  const found = steps.find(({ id }) => firstOutput(shown[id]?.outputs ?? {}))
  return (found ?? steps.at(-1))?.id ?? null
}

/** The objects that were counted in these regions: the node gives them as another result. */
export function countedIn(item: ResultItem, outputs: ItemResult['outputs']): { id: string; count: number } | null {
  const found = Object.values(outputs)
    .flat()
    .find(({ type, rows }) => type === 'Objects' && rows)
  return item.type === 'Regions' && found?.rows ? { id: found.id, count: found.rows.count } : null
}

const isPhoto = ({ raster }: ResultItem): boolean => raster?.dtype === 'uint8' && (raster.bands ?? 1) >= 3

/**
 * The image to draw labels or objects on: the nearest one before the node that has the same size. A photo in colour comes
 * before what was computed from it, such as a colour index, because people see best there what is a plant and what isn't.
 * If there is no image, for example for outlines that somebody drew by hand, any one of this size will do, because all are
 * of the same item.
 */
export function imageBelow(graph: Graph, shown: Results, node: string, size: Raster): Below | null {
  const imageOf = (id: string) =>
    Object.values(shown[id]?.outputs ?? {})
      .flat()
      .find((item) => item.type === 'Image' && item.raster?.width === size.width && item.raster.height === size.height)
  const seen = new Set([node])
  let nearest: Below | null = null
  for (const id of seen) {
    const item = id === node ? undefined : imageOf(id)
    if (item && isPhoto(item)) return { node: id, item }
    if (item) nearest ??= { node: id, item }
    for (const wire of graph.wires) if (wire.target === id) seen.add(wire.source)
  }
  if (nearest) return nearest
  for (const { id } of graph.nodes) {
    const item = seen.has(id) ? undefined : imageOf(id)
    if (item) return { node: id, item }
  }
  return null
}
