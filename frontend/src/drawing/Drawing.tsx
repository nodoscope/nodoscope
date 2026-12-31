import { ImageDown } from 'lucide-react'
import { lazy, Suspense, useEffect, useMemo } from 'react'
import { useShallow } from 'zustand/react/shallow'
import { aboutImage } from '../api/artifacts'
import type { Param, Sheet } from '../api/contracts.gen'
import { outputOf } from '../graph/catalog'
import { infoOf, originOf } from '../graph/connect'
import { imageBelow } from '../graph/shown'
import { stepOf } from '../graph/types'
import { t } from '../i18n'
import { setParam, start } from '../store/actions'
import { useFlow } from '../store/flow'
import { useItems } from '../store/items'
import { useLibrary } from '../store/library'
import { GOOD, useLight, useStatus } from '../store/status'
import { useChoices } from '../store/viewer'
import { useAnswer } from '../ui/answer'
import { Button } from '../ui/Button'
import { usesKeys } from '../ui/focus'
import { Empty, Nothing } from '../viewer/Notices'
import { useStage } from '../viewer/stageState'
import type { Base } from './sheets'

const Areas = lazy(() => import('./Areas'))
const Points = lazy(() => import('./Points'))

/** The image that the user draws on, and what is on it so far. */
export function Drawing({ node, param }: { node: string; param: Param }) {
  const catalog = useLibrary((library) => library.catalog)
  const shown = useStatus((status) => status.shown)
  const missing = useStage((stage) => stage.missing)
  const from = useFlow(useShallow((flow) => originOf(catalog, flow.graph, { node, port: param.of ?? '' })))
  const sheets = useFlow((flow) => stepOf(flow.graph, node)?.data.params[param.name] as Sheet[] | undefined)
  const item = (from && shown[from.node]?.outputs[from.port]?.[0]) ?? null
  const raster = item?.raster
  const below = useFlow(useShallow((flow) => (raster ? imageBelow(flow.graph, shown, node, raster) : null)))
  const look = useChoices((choices) => (below ? choices.looks[below.node] : undefined))
  const total = useLight(from?.node ?? '')?.total
  const expands = useFlow((flow) => !!from && !!outputOf(infoOf(catalog, flow.graph, from.node), from.port)?.expands)
  const all = useItems(useShallow(({ node, keys }) => (node === from?.node ? keys : NOBODY)))

  // All that belongs together comes at once, so nobody draws on an image while the page thinks of another one.
  const key = item && below && JSON.stringify([item.key, item.id, below.item.id])
  const { value: ready } = useAnswer(key, async () => {
    if (!item || !below) return null
    const [place, about] = await Promise.all([aboutImage(item.id), aboutImage(below.item.id)])
    return { key, item, place, from: below.node, id: below.item.id, about }
  })
  const base = useMemo((): Base | null => {
    if (!ready?.item.raster) return null
    const { width, height, pixel_size, crs, transform } = ready.item.raster
    const ground = ready.place.places && crs && transform ? { crs, transform } : null
    const { key } = ready.item
    const names = total === 1 && !expands ? [key] : all.includes(key) ? all : null
    return { key, width, height, pixel: pixel_size, ground, several: names?.length !== 1, names }
  }, [ready, total, expands, all])
  const image = useMemo(() => ready && { id: ready.id, about: ready.about, look }, [ready, look])

  const waits = !!from && !item && !missing
  useEffect(() => {
    if (waits && usesKeys()) document.querySelector<HTMLElement>('.viewer [data-first]')?.focus()
  }, [waits])

  if (missing) return <Empty text={t('draw.noGraphics')} />
  if (!from) return <Empty text={t('draw.noWire')} />
  if (!item) {
    const { state } = shown[from.node] ?? {}
    return (
      <Nothing node={from.node} known={!!state && !GOOD.includes(state)} text={t('draw.noImage')}>
        <Button data-first icon={ImageDown} onClick={() => void start({ to: from.node })}>
          {t('draw.getImage')}
        </Button>
      </Nothing>
    )
  }
  if (!ready || !base || !image) return null
  const Work = param.kind === 'areas' ? Areas : Points
  return (
    <Suspense fallback={<div className="min-h-0 flex-1" />}>
      <Work
        key={ready.key} // another image begins without a chosen region or an unfinished one
        node={node}
        from={ready.from}
        image={image}
        base={base}
        sheets={sheets ?? NONE}
        change={(next, merge = '') => setParam(node, param.name, next.length ? next : null, merge)}
      />
    </Suspense>
  )
}

const NONE: Sheet[] = []
const NOBODY: string[] = []
