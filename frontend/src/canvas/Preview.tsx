import { Download, FileText } from 'lucide-react'
import { memo } from 'react'
import { rowsOf } from '../api/artifacts'
import { address } from '../api/ask'
import type { NodeInfo, ResultItem, WireType } from '../api/contracts.gen'
import { firstOutput, isPicture } from '../graph/shown'
import { t } from '../i18n'
import { countOf, nameOf, pixelText, valueText } from '../i18n/units'
import { useReason } from '../store/reason'
import { watch } from '../store/screen'
import { GOOD, type Shown, useBusy, useLight, useStatus } from '../store/status'
import { useAnswer } from '../ui/answer'
import { TYPE_ICON } from '../ui/icons'
import { SmallPicture } from './SmallPicture'

const PIXELS = 512 // of a preview, so that it stays sharp when the canvas is zoomed in

/** What the node made of the watched item. Its place is there from the beginning, so that nothing moves in a run. */
export const Preview = memo(function Preview({ node, info }: { node: string; info: NodeInfo }) {
  const shown = useStatus((status) => status.shown[node])
  const first = shown && firstOutput(shown.outputs)
  const type = first?.item.type ?? info.outputs[0]?.type
  if (!type) return null
  const place = first && type === 'File' && isPicture(first.item) ? PLACE.Image : PLACE[type]
  const written = type === 'Table' || (type === 'File' && !!first && !isPicture(first.item))
  const old = written ? '**:text-faint' : 'opacity-40 grayscale' // words can still be read
  return (
    <div className="preview px-2 pb-1">
      {/* biome-ignore lint/a11y/noStaticElementInteractions: the menu of the node has "Show its results" too */}
      {/* biome-ignore lint/a11y/useKeyWithClickEvents: same */}
      <div
        onClick={() => watch(node)}
        className={`relative grid cursor-pointer place-items-center overflow-hidden rounded-md bg-field ${place}`}
      >
        {first ? (
          <div className={`size-full ${shown.fresh ? '' : old}`}>
            <Content node={node} port={first.port} item={first.item} />
          </div>
        ) : (
          <Nothing node={node} type={type} />
        )}
      </div>
      <div className="flex h-6 items-center text-2xs text-faint">
        <span className="min-w-0 flex-1 truncate">{first && caption(shown, first.item)}</span>
        {first && type === 'File' && isPicture(first.item) && <DownloadLink node={node} item={first.item} />}
      </div>
    </div>
  )
})

/** An empty place. If a node before this one is the reason, or if this image was left out, it says so. */
function Nothing({ node, type }: { node: string; type: WireType }) {
  const reason = useReason(node)
  const light = useLight(node)
  const busy = useBusy(node)
  const Icon = TYPE_ICON[type]
  const text = reason?.text ?? (!busy && light && GOOD.includes(light.state) ? t('preview.notThis') : '')
  if (text) return <p className="px-3 text-center text-2xs text-faint">{text}</p>
  return <Icon size={18} aria-hidden="true" className="text-line" />
}

const PLACE: Record<WireType, string> = {
  Image: 'aspect-4/3',
  Labels: 'aspect-4/3',
  Objects: 'aspect-4/3',
  Regions: 'aspect-4/3',
  Table: 'h-28',
  Model: 'h-11',
  File: 'h-11',
}

function Content({ node, port, item }: { node: string; port: string; item: ResultItem }) {
  if (item.type === 'Table') return <SmallTable id={item.id} />
  if (item.type === 'File' && !isPicture(item)) return <SmallFile node={node} port={port} item={item} />
  return <SmallPicture node={node} item={item} pixels={PIXELS} />
}

const ROWS = 4
const COLUMNS = 3

function SmallTable({ id }: { id: string }) {
  const { value: page } = useAnswer(id, () => rowsOf(id, { limit: ROWS }))
  return (
    <div className="size-full overflow-hidden">
      <table className="w-full table-fixed text-2xs">
        <thead>
          <tr>
            {page?.columns.slice(0, COLUMNS).map((column) => (
              <th key={column.name} className="truncate px-1.5 py-1 text-left font-medium text-soft">
                {nameOf(column)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {page?.rows.map((row, index) => (
            <tr key={page.numbers[index]} className="border-line border-t">
              {row.slice(0, COLUMNS).map((value, column) => (
                <td key={page.columns[column]?.name} className="truncate px-1.5 py-1 tabular-nums">
                  {valueText(value)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function SmallFile({ node, port, item }: { node: string; port: string; item: ResultItem }) {
  return (
    <div className="flex size-full items-center gap-2 px-2">
      <FileText size={20} className="shrink-0 text-faint" aria-hidden="true" />
      <span className="min-w-0 flex-1 truncate">{item.name}</span>
      <DownloadLink node={node} item={item} key={port} />
    </div>
  )
}

/** `named`: where there is nothing else that one could do. */
export function DownloadLink({ node, item, named }: { node: string; item: ResultItem; named?: boolean }) {
  const from = useStatus((status) => status.from[node])
  if (!from) return null
  return (
    <a
      href={address(`/api/results/${from}/nodes/${node}/file`, { artifact: item.id })}
      download={item.name}
      data-tip={named ? undefined : t('file.download')}
      aria-label={t('file.download')}
      onClick={(event) => event.stopPropagation()}
      className={`nodrag button ${named ? '' : 'small square plain'}`}
    >
      <Download size={14} aria-hidden="true" />
      {named && t('file.download')}
    </a>
  )
}

function caption(shown: Shown, item: ResultItem): string {
  const size = item.type === 'Image' && item.raster
  const parts = [
    item.type === 'File' && isPicture(item) && item.name,
    countOf(item),
    size && t('size.pixels', { width: size.width, height: size.height }),
    size && (size.pixel_size ? t('size.perPixel', { size: pixelText(size.pixel_size) }) : t('size.unknown')),
    !shown.fresh && t('preview.old'),
    shown.partial && t('preview.partial'),
  ]
  return parts.filter(Boolean).join(' · ')
}
