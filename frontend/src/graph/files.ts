import type { JsonValue } from '../api/contracts.gen'
import type { Catalog } from './catalog'
import { infoOf } from './connect'
import { setParam } from './edit'
import { inOrder } from './places'
import { type Graph, type Port, type StepNode, stepOf } from './types'

// The files that a workflow reads. The user chooses them on its nodes.

/** Sample data is written like this, so that it is found on every computer. */
export const SAMPLE = 'sample:'

type Choice = Port & { value: JsonValue | undefined; optional: boolean }

/** A kind of node that reads from a file, and its input for that file */
export type Reader = { type: string; port: string }

/** Plots that are in a file already don't have to be drawn. Both kinds of nodes have the same ports, so all wires fit. */
const READERS: Record<string, Reader> = { 'core.draw_regions': { type: 'core.load_regions', port: 'file' } }

/** What could take the place of this node, as long as nobody has drawn anything in it. */
export function readerFor(step: StepNode | undefined): Reader | null {
  const { type = '', params } = step?.data ?? {}
  return [params?.areas ?? []].flat().length ? null : (READERS[type] ?? null)
}

/** In the order in which people read a workflow. Muted nodes need no files. */
const choices = (catalog: Catalog, graph: Graph): Choice[] =>
  inOrder(graph.nodes)
    .filter(({ data }) => data.mode === 'run')
    .flatMap(({ id, data }) =>
      (infoOf(catalog, graph, id)?.inputs ?? [])
        .filter(({ picker }) => picker)
        .map(({ name, optional }) => ({ node: id, port: name, value: data.params[name], optional })),
    )

/** Where the user still has to choose something. */
export const filesMissing = (catalog: Catalog, graph: Graph): Port[] =>
  choices(catalog, graph)
    .filter(({ value, optional }) => value === undefined && !optional)
    .map(({ node, port }) => ({ node, port }))

/** What the user has chosen, and no sample data. */
export const ownFiles = (catalog: Catalog, graph: Graph): (Port & { value: JsonValue })[] =>
  choices(catalog, graph).flatMap(({ node, port, value }) => {
    const [first] = [value].flat()
    return value !== undefined && typeof first === 'string' && !first.startsWith(SAMPLE) ? [{ node, port, value }] : []
  })

/** `next` with the files of the user in `graph`. Each goes to a node of the same kind that waits for some. */
export function withFilesOf(catalog: Catalog, graph: Graph, next: Graph): Graph {
  const kindOf = (all: Graph, { node, port }: Port) => `${stepOf(all, node)?.data.type}.${port}`
  let result = next
  for (const file of ownFiles(catalog, graph)) {
    const place = filesMissing(catalog, result).find((each) => kindOf(result, each) === kindOf(graph, file))
    if (place) result = setParam(result, place.node, infoOf(catalog, result, place.node), place.port, file.value)
  }
  return result
}
