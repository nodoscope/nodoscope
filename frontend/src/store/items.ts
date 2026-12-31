import { create } from 'zustand'
import { ask } from '../api/ask'
import type { ItemList, NodeState } from '../api/contracts.gen'
import { drawnIn } from '../graph/catalog'
import { infoOf, originOf } from '../graph/connect'
import { isStep } from '../graph/types'
import { useFlow } from './flow'
import { catalog } from './library'
import { attempt, useScreen } from './screen'
import { resultsOf, sourceOf, useStatus, watchItem } from './status'

// The list of items that the user can go through: photos, wells or tiles. It belongs to the watched node. If that has only
// one, or none is watched, it belongs to the node that has left some images out, or else to the first one with several.

type Items = {
  node: string | null
  keys: string[]
  states: NodeState[]
  /** For items with a warning: the nodes that say one */
  warnings: Record<string, string[]>
}

const NONE: Items = { node: null, keys: [], states: [], warnings: {} }

export const useItems = create<Items>()(() => NONE)

const infoHere = (id: string) => infoOf(catalog(), useFlow.getState().graph, id)

/** A node that runs once can make several items: the pieces of a map, or the photos that it has left. */
const expands = (id: string): boolean => !!infoHere(id)?.outputs[0]?.expands

/** It gets all images and gives some of them on. */
const leavesOut = (id: string): boolean =>
  expands(id) &&
  infoHere(id)?.outputs[0]?.type === 'Image' &&
  !!infoHere(id)?.inputs.some(({ all, type }) => all && type === 'Image')

/** The run or the check that knows all items of this node. A run of one item doesn't, nor does one that has just begun. */
function listOf(id: string): string | null {
  const status = useStatus.getState()
  const { run, check } = status
  const least = expands(id) ? 1 : 2
  const knows = (source: typeof run | typeof check) => (source?.lights[id]?.total ?? 0) >= least
  if (run && !run.info.only && knows(run) && sourceOf(status, id) === 'run') return run.info.id
  return check && knows(check) ? check.id : null
}

/** The nodes whose items may be listed, the best one first. */
export function listedNodes(): string[] {
  const { watched, drawing } = useScreen.getState()
  const { graph } = useFlow.getState()
  const param = drawing && watched ? drawnIn(infoHere(watched)) : undefined
  // Before the first point is set, a node that counts by hand knows no images. The one that gives them does.
  const images = param && originOf(catalog(), graph, { node: watched ?? '', port: param.of ?? '' })?.node
  const all = graph.nodes.filter(isStep).map(({ id }) => id)
  const nodes = images ? [images] : [watched, ...all.filter(leavesOut).reverse(), ...all]
  return [...new Set(nodes)].filter((id) => id !== null).filter(listOf)
}

/** Does this list help the user? Whoever looks at an image that was left out goes through all images. */
function suits(node: string, { keys }: ItemList): boolean {
  const { watched, drawing } = useScreen.getState()
  const { item } = useStatus.getState()
  const gone = item !== null && !keys.includes(item)
  return drawing || (keys.length > 1 && !(gone && node !== watched && leavesOut(node)))
}

let asked = 0

export async function loadItems() {
  asked += 1
  const number = asked
  try {
    for (const node of listedNodes()) {
      const found = await ask<ItemList>(itemsOf(listOf(node) ?? '', node))
      if (number !== asked) return
      if (suits(node, found)) {
        useItems.setState({ node, ...found })
        return
      }
    }
    useItems.setState(NONE)
  } catch {
    // The results are forgotten or the server is gone. The next check brings new ones.
  }
}

/** The first item with which this node failed. */
export const watchFailed = (node: string) => watchFirst(node, ({ states }, _, at) => states[at] === 'failed')

/** The first item about which this node says a warning. */
export const watchWarned = (node: string) =>
  watchFirst(node, ({ warnings }, key) => warnings[key]?.includes(node) ?? false)

/** The first item that this node has. */
export const watchSome = (node: string) => watchFirst(node, () => true)

async function watchFirst(node: string, fits: (list: ItemList, key: string, at: number) => boolean) {
  const results = resultsOf(useStatus.getState(), node)
  if (!results) return
  const found = await attempt(() => ask<ItemList>(itemsOf(results, node)))
  const key = found?.keys.find((each, at) => fits(found, each, at))
  if (key !== undefined) watchItem(key)
}

const itemsOf = (results: string, node: string) => `/api/results/${results}/nodes/${encodeURIComponent(node)}/items`

/** The image before or after the one that is shown. */
export function neighbour(step: 1 | -1) {
  const { keys } = useItems.getState()
  const at = keys.indexOf(useStatus.getState().item ?? '')
  const next = keys[at < 0 ? 0 : at + step]
  if (next !== undefined) watchItem(next)
}

/** Keeps the list up to date. During a run at most once a second. */
export function followItems() {
  let timer: ReturnType<typeof setTimeout> | undefined
  const soon = (wait: number) => {
    if (timer) return
    timer = setTimeout(() => {
      timer = undefined
      void loadItems()
    }, wait)
  }
  const fits = (item: string | null) => {
    const { node, keys } = useItems.getState()
    return !item || (keys.includes(item) && listedNodes()[0] === node)
  }
  useStatus.subscribe((now, old) => {
    if (now.check !== old.check || now.run?.ended !== old.run?.ended) soon(0)
    else if (now.item !== old.item && !fits(now.item)) soon(0)
    else if (now.run !== old.run) soon(1000)
  })
  useScreen.subscribe((now, old) => {
    if (now.watched !== old.watched || now.drawing !== old.drawing) soon(0)
  })
}
