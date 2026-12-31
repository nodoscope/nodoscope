import { firstOutput } from '../graph/shown'
import { t } from '../i18n'
import { useTitle } from './library'
import { lightOf, useStatus } from './status'

/** Why a node has nothing for the watched item, if a node before it is to blame. The user can look at that one. */
export function useReason(node: string): { node: string; text: string } | null {
  const because = useStatus((status) => status.shown[node]?.because ?? null)
  const waits = useStatus((status) => because !== null && lightOf(status, because)?.state === 'incomplete')
  const older = useStatus((status) => firstOutput(status.shown[node]?.outputs ?? {}) !== null)
  const title = useTitle(because)
  if (!because || !title) return null
  const failed = older ? 'skipped.failed.older' : 'skipped.failed'
  return { node: because, text: t(waits ? 'skipped.waits' : failed, { node: title }) }
}
