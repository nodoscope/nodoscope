import type { NodeChanged } from '../api/contracts.gen'
import { left } from '../i18n/time'
import { useStatus } from './status'

/** What a node is at, and how long it will still need: "Straightening the photos" and "about 8 min left" */
export function doing(light: NodeChanged | null, step = ''): string[] {
  if (light?.state !== 'running') return []
  // Of several items, each is at something else.
  return [light.total === 1 ? step : '', light.left === null ? '' : left(light.left)].filter(Boolean)
}

export const useDoing = (light: NodeChanged | null): string[] =>
  doing(
    light,
    useStatus((status) => (light ? status.doing[light.node] : undefined)),
  )
