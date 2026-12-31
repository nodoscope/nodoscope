import { Eye, EyeOff, Maximize, Minus, Plus, Ruler } from 'lucide-react'
import type { ReactNode } from 'react'
import { useShallow } from 'zustand/react/shallow'
import type { Pyramid } from '../api/contracts.gen'
import { keysOf } from '../canvas/keys'
import { t } from '../i18n'
import { toggleMeasuring, toggleOverlay, useChoices } from '../store/viewer'
import { Button } from '../ui/Button'
import { Brightness } from './Brightness'
import { showAll, useLooking, wholePixels, zoomBy } from './looking'
import { useStage } from './stageState'

type Props = {
  /** The node that the image comes from */
  node: string | null
  about: Pyramid | null
  /** There is something on top of the image that can be hidden */
  found: boolean
  /** Lengths can be measured */
  ruler: boolean
  /** At the end of the row */
  children?: ReactNode
}

/** What the user can do with a picture. */
export function Tools({ node, about, found, ruler, children }: Props) {
  const zoom = useLooking((looking) => looking.view?.zoom)
  const { overlay, measuring } = useChoices(useShallow(({ overlay, measuring }) => ({ overlay, measuring })))
  const missing = useStage((stage) => stage.missing)
  const percent = zoom === undefined ? 0 : 100 * 2 ** zoom
  return (
    <div role="toolbar" aria-label={t('viewer.tools')} className="flex h-8 shrink-0 items-center gap-0.5 px-1.5">
      {!missing && (
        <>
          <Button icon={Minus} small look="plain" tip={t('zoom.out')} onClick={() => zoomBy(-1)} />
          <Button small look="plain" className="w-14 px-0! tabular-nums" tip={t('zoom.pixels')} onClick={wholePixels}>
            {t('zoom.level', { n: percent < 10 ? Number(percent.toFixed(1)) : Math.round(percent) })}
          </Button>
          <Button icon={Plus} small look="plain" tip={t('zoom.in')} onClick={() => zoomBy(1)} />
          <Button icon={Maximize} small look="plain" tip={t('viewer.fit')} onClick={showAll} />
        </>
      )}
      {!missing && (ruler || (node && about)) && <span className="mx-1 h-4 w-px bg-line" />}
      {!missing && ruler && (
        <Button
          icon={Ruler}
          small
          look="plain"
          tip={t('viewer.measure')}
          keys={keysOf('measure')}
          aria-pressed={measuring}
          onClick={toggleMeasuring}
        />
      )}
      {!missing && node && about && <Brightness node={node} about={about} />}
      {found && (
        <Button
          icon={overlay ? Eye : EyeOff}
          small
          look="plain"
          tip={t(overlay ? 'viewer.overlay.hide' : 'viewer.overlay.show')}
          keys={keysOf('overlay')}
          onClick={toggleOverlay}
        />
      )}
      {ruler && measuring && <span className="ml-1 truncate text-soft">{t('viewer.measure.how')}</span>}
      {children}
    </div>
  )
}
