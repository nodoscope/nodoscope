import { FolderOpen, Pencil } from 'lucide-react'
import type { JsonValue, Param, Sheet } from '../../api/contracts.gen'
import { readerFor } from '../../graph/files'
import { stepOf } from '../../graph/types'
import { count, t } from '../../i18n'
import { useFlow } from '../../store/flow'
import { draw, openDialog } from '../../store/screen'
import { Button } from '../../ui/Button'

type Props = { id: string; node: string; param: Param; value: JsonValue }

/** Plots or points. The user draws them in the viewer, and this button leads there. Plots can be in a file already. */
export function DrawControl({ id, node, param, value }: Props) {
  const reader = useFlow((flow) => readerFor(stepOf(flow.graph, node)))
  const kind = param.kind === 'areas' ? 'areas' : 'points'
  const drawn = drawnText(kind, (value as Sheet[] | null) ?? [])
  const text = drawn ?? t(`draw.${kind}`)
  // Whoever tells the computer what to press says what the button says, and not only the name of the setting.
  const nameOf = (button: string) => `${param.label}: ${button}`
  return (
    <div className="flex gap-1">
      <Button
        id={id}
        icon={Pencil}
        small
        className="min-w-0 flex-1 justify-start!"
        aria-label={nameOf(text)}
        onClick={() => draw(node)}
      >
        <span className={`truncate font-normal ${drawn ? '' : 'text-stale'}`}>{text}</span>
      </Button>
      {reader && (
        <Button
          icon={FolderOpen}
          small
          tip={t('draw.file.tip')}
          aria-label={nameOf(t('draw.file'))}
          onClick={() => openDialog({ name: 'files', node, ...reader })}
        >
          <span className="font-normal">{t('draw.file')}</span>
        </Button>
      )}
    </div>
  )
}

/** "2 regions · 64 plots", or null if there is nothing yet. */
export function drawnText(kind: 'areas' | 'points', sheets: Sheet[]): string | null {
  if (!sheets.length) return null
  if (kind === 'points') {
    const points = sheets.reduce((sum, sheet) => sum + (sheet.points?.length ?? 0), 0)
    return [count('count.points', points), sheets.length > 1 && count('count.images', sheets.length)]
      .filter(Boolean)
      .join(' · ')
  }
  const areas = sheets.flatMap((sheet) => sheet.areas ?? [])
  const plots = areas.reduce((sum, { plots }) => sum + (plots ? (plots.rows ?? 1) * (plots.columns ?? 1) : 1), 0)
  return [count('count.regions', areas.length), areas.some(({ plots }) => plots) && count('count.plots', plots)]
    .filter(Boolean)
    .join(' · ')
}
