import { useViewport } from '@xyflow/react'
import { Map as MapIcon, Maximize, Minus, Plus, Redo2, Undo2 } from 'lucide-react'
import { keysOf } from '../canvas/keys'
import { showNodes, zoomIn, zoomOut, zoomTo } from '../canvas/view'
import { t } from '../i18n'
import { redo, undo } from '../store/actions'
import { useFlow } from '../store/flow'
import { useScreen } from '../store/screen'
import { Button } from '../ui/Button'

/** At the lower edge of the canvas, inside of React Flow. */
export function CanvasTools() {
  const { zoom } = useViewport()
  const minimap = useScreen((screen) => screen.minimap)
  const past = useFlow((flow) => flow.past.length > 0)
  const future = useFlow((flow) => flow.future.length > 0)
  return (
    <div
      role="toolbar"
      aria-label={t('canvas.tools')}
      className="flex items-center gap-0.5 rounded-lg border border-line bg-panel p-0.5 shadow-sm"
    >
      <Button icon={Undo2} small look="plain" tip={t('undo')} keys={keysOf('undo')} disabled={!past} onClick={undo} />
      <Button icon={Redo2} small look="plain" tip={t('redo')} keys={keysOf('redo')} disabled={!future} onClick={redo} />
      <span className="mx-0.5 h-4 w-px bg-line" />
      <Button icon={Minus} small look="plain" tip={t('zoom.out')} keys={keysOf('zoomOut')} onClick={zoomOut} />
      <Button small look="plain" className="w-12 px-0! tabular-nums" tip={t('zoom.whole')} onClick={() => zoomTo(1)}>
        {t('zoom.level', { n: Math.round(100 * zoom) })}
      </Button>
      <Button icon={Plus} small look="plain" tip={t('zoom.in')} keys={keysOf('zoomIn')} onClick={zoomIn} />
      <Button icon={Maximize} small look="plain" tip={t('fit')} keys={keysOf('fit')} onClick={() => showNodes()} />
      <Button
        icon={MapIcon}
        small
        look="plain"
        tip={t('minimap.tip')}
        keys={keysOf('minimap')}
        aria-pressed={minimap}
        onClick={() => useScreen.setState({ minimap: !minimap })}
      />
    </div>
  )
}
