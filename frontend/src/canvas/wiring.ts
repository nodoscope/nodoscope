import { create } from 'zustand'
import type { WireType } from '../api/contracts.gen'
import { inputOf, outputOf } from '../graph/catalog'
import { infoOf, whyNot } from '../graph/connect'
import { isStep, type Port } from '../graph/types'
import { useFlow } from '../store/flow'
import { catalog } from '../store/library'

// While the user pulls a wire, every port shows whether it fits. That is worked out once, when the wire is taken, and not
// again at each movement of the pointer.

export type Side = 'output' | 'input'
export type LooseEnd = Port & { side: Side; type: WireType }

/** "threshold image input" */
const nameOf = (node: string, port: string, side: Side) => `${node} ${port} ${side}`

export const useWiring = create<{ end: LooseEnd | null; fits: Set<string> }>()(() => ({ end: null, fits: new Set() }))

export function takeWire(node: string, port: string, side: Side) {
  const { graph } = useFlow.getState()
  const info = infoOf(catalog(), graph, node)
  const type = (side === 'output' ? outputOf(info, port) : inputOf(info, port))?.type
  if (!type) return
  const end = { node, port, side, type }
  const fits = new Set([nameOf(node, port, side)])
  for (const other of graph.nodes.filter(isStep)) {
    const about = catalog().byId.get(other.data.type)
    if (!about || other.id === node) continue
    for (const { name } of side === 'output' ? about.inputs : about.outputs) {
      const far = { node: other.id, port: name }
      const [from, to] = side === 'output' ? [end, far] : [far, end]
      if (!whyNot(catalog(), graph, from, to)) fits.add(nameOf(other.id, name, side === 'output' ? 'input' : 'output'))
    }
  }
  useWiring.setState({ end, fits })
}

export const dropWire = () => useWiring.setState({ end: null, fits: new Set() })

export const useFits = (node: string, port: string, side: Side): 'yes' | 'no' | undefined =>
  useWiring(({ end, fits }) => (end ? (fits.has(nameOf(node, port, side)) ? 'yes' : 'no') : undefined))
