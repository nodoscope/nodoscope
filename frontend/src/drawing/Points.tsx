import { CircleSlash2, Undo2 } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { useShallow } from 'zustand/react/shallow'
import { outlinesOf, valuesOf } from '../api/artifacts'
import type { Outlines } from '../api/shapes'
import { drawnText } from '../canvas/fields/DrawControl'
import { infoOf, originOf } from '../graph/connect'
import { count, show, t } from '../i18n'
import { start } from '../store/actions'
import { useFlow } from '../store/flow'
import { useLibrary } from '../store/library'
import { useStatus } from '../store/status'
import { toggleOverlay, useChoices } from '../store/viewer'
import { useAnswer } from '../ui/answer'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { useRows } from '../ui/rows'
import { Board, Names, type Pointer, spotOf } from '../viewer/Board'
import { DOT, markLayers, pointLayer } from '../viewer/layers'
import { showPart, useLooking } from '../viewer/looking'
import { namesIn, onEdge, type Region, regionsOf } from '../viewer/names'
import { type Spot, scaleOf, toImage } from '../viewer/place'
import { boxesOf, nearest, only, rowsAt } from '../viewer/shapes'
import { Desk, factsOf, Hint, NotShown, type Work } from './Desk'
import { type Base, type Counted, imagesWith, nothingIn, pointsOn, withoutPoint, withPoint } from './sheets'

const REACH = 8 // pixels around a point in which a click takes it away
const TWICE = 400 // milliseconds. A double click is meant as one
const MOST = 12_000 // regions

/** Regions that are counted one by one. */
type Regions = { outlines: Outlines; boxes: Float32Array; names: string[]; places: Region[] }

/** Points on all objects that the user sees. */
export default function Points({ node, from, image, base, sheets, change }: Work) {
  const { frame, view } = useLooking()
  const overlay = useChoices((choices) => choices.overlay)
  const [pointer, setPointer] = useState<Pointer>(null)
  const counted = useMemo(() => pointsOn(sheets, base), [sheets, base])
  const dots = useMemo(() => Float32Array.from(counted.points?.flat() ?? []), [counted])
  const { regions, missing } = useRegions(node, base)
  const [visited, setVisited] = useState<number | null>(null) // the region that the user counts now

  /** How many points are in each region. */
  const inside = useMemo(() => {
    const counts = new Uint32Array(regions?.names.length ?? 0)
    if (!regions) return counts
    for (const [x, y] of counted.points ?? []) {
      for (const row of rowsAt(regions.outlines, regions.boxes, x, y)) counts[row] = (counts[row] ?? 0) + 1
    }
    return counts
  }, [regions, counted])

  const nearOne = ({ x, y }: Spot) => (view && overlay ? nearest(dots, x, y, REACH / scaleOf(view)) : -1)
  const spot = spotOf(pointer, frame)
  const pointed = view && spot ? nearOne(toImage(view, frame, spot)) : -1

  const last = useRef<{ time: number; at: Spot } | null>(null)
  function click(at: Spot) {
    if (!view) return
    const [now, before] = [performance.now(), last.current]
    const twice = before && now - before.time < TWICE && Math.hypot(at.x - before.at.x, at.y - before.at.y) <= REACH
    last.current = twice ? null : { time: now, at }
    if (twice) return
    if (!overlay) toggleOverlay()
    const place = toImage(view, frame, at)
    const old = nearOne(place)
    const { x, y } = place
    const here = regions ? rowsAt(regions.outlines, regions.boxes, x, y).map((row) => regions.names[row] ?? '') : []
    change(old < 0 ? withPoint(sheets, base, [x, y], here) : withoutPoint(sheets, base, old))
  }

  const layers = useMemo(() => {
    const [x, y] = [dots[2 * pointed], dots[2 * pointed + 1]]
    return [
      ...(regions && overlay ? markLayers('areas', regions.outlines, null, 1.2) : []),
      ...(regions && overlay
        ? markLayers(
            'visited',
            only(regions.outlines, (row) => row === visited),
          )
        : []),
      pointLayer(overlay ? dots : null, null, undefined, DOT),
      ...(x === undefined || y === undefined ? [] : markLayers('pointed', null, { x, y })),
    ]
  }, [regions, visited, dots, pointed, overlay])

  const texts = useMemo(
    () =>
      regions?.names.map((name, row) => [name, countText(name, inside[row] ?? 0, counted)].filter(Boolean).join(' · ')),
    [regions, inside, counted],
  )
  const names = useMemo(() => {
    if (!regions || !texts || !view || !overlay) return []
    const { outlines, places } = regions
    return onEdge(namesIn(outlines, places, texts, view, frame), outlines, places, view, frame)
  }, [regions, texts, view, frame, overlay])

  const facts = factsOf(counted.points && drawnText('points', [{ points: counted.points }]), base)
  const look = (looked: boolean, region: string | null = null) => change(nothingIn(sheets, base, region, looked))
  const done = counted.points?.length
  const hint = done === undefined ? 'draw.points.how' : done > 0 && done <= 3 ? 'draw.points.again' : null
  return (
    <Desk
      from={from}
      image={image}
      facts={facts}
      bar={<Total counted={counted} onLook={look} regions={!!regions} />}
      picture={
        <Board
          size={base}
          pixel={base.pixel}
          image={image}
          label={facts}
          layers={layers}
          pointer={pointer}
          onPointer={setPointer}
          onClick={click}
          drawing
          cursor={pointed < 0 ? 'cursor-crosshair' : 'cursor-pointer'}
        >
          <Names names={names} />
          {hint && <Hint text={t(hint)} pointer={spot} low />}
        </Board>
      }
    >
      <NotShown lost={counted.lost} sheets={sheets} base={base} change={change} />
      {missing && (
        <Box look="plain" className="m-2" text={t('draw.noRegions')}>
          <Button small className="mt-1.5" onClick={() => void start({ to: missing })}>
            {t('draw.getRegions')}
          </Button>
        </Box>
      )}
      {!missing && <Images done={imagesWith(sheets, base)} total={base.names?.length ?? 0} regions={!!regions} />}
      {regions && (
        <RegionList
          regions={regions}
          inside={inside}
          counted={counted}
          onLook={look}
          visited={visited}
          onVisit={({ row, left, top, right, bottom }) => {
            setVisited(row)
            showPart(left, top, right, bottom)
          }}
        />
      )}
    </Desk>
  )
}

/** "12", or "0" if somebody has looked and found nothing. Empty: nobody has looked. */
const countText = (name: string, points: number, { none }: Counted): string =>
  points || none.includes(name) ? show(points) : ''

/** The regions that are connected to the node. `missing`: the node that has to run first, before it gives them. */
function useRegions(node: string, base: Base): { regions: Regions | null; missing: string | null } {
  const catalog = useLibrary((library) => library.catalog)
  const from = useFlow(
    useShallow((flow) => {
      const input = infoOf(catalog, flow.graph, node)?.inputs.find(({ type }) => type === 'Regions')
      return input ? originOf(catalog, flow.graph, { node, port: input.name }) : null
    }),
  )
  const item = useStatus((status) => from && status.shown[from.node]?.outputs[from.port]?.[0])
  const { width, height } = item?.rows?.raster ?? {}
  const fits = width === base.width && height === base.height
  const { value } = useAnswer(item && fits ? item.id : null, async (): Promise<Regions | null> => {
    if (!item) return null
    const [outlines, names] = await Promise.all([outlinesOf(item.id, { limit: MOST }), valuesOf(item.id, 'region')])
    const boxes = boxesOf(outlines)
    return { outlines, boxes, names: names.map(String), places: regionsOf(outlines, boxes) }
  })
  return { regions: value, missing: from && !item ? from.node : null }
}

type OnLook = (looked: boolean, region?: string | null) => void

/** How many there are on this image, and a way to say that there are none. */
function Total({ counted: { points }, regions, onLook }: { counted: Counted; regions: boolean; onLook: OnLook }) {
  if (points && (points.length || regions)) {
    return <span className="px-1.5 font-medium">{count('count.points', points.length)}</span>
  }
  if (regions) return <span className="px-1.5 text-soft">{t('draw.notCounted')}</span>
  return points ? (
    <>
      <span className="px-1.5 font-medium">{t('draw.nothing')}</span>
      <Button icon={Undo2} small onClick={() => onLook(false)}>
        {t('draw.nothing.back')}
      </Button>
    </>
  ) : (
    <Button icon={CircleSlash2} small tip={t('draw.nothing.tip')} onClick={() => onLook(true)}>
      {t('draw.nothing')}
    </Button>
  )
}

/** On how many images somebody has counted. */
function Images({ done, total, regions }: { done: number; total: number; regions: boolean }) {
  if (total < 2 && regions) return null
  return (
    <p className={`p-3 text-soft ${regions ? 'pb-1' : ''}`}>
      {total > 1 ? t('draw.images', { done, total }) : t('draw.points.about')}
    </p>
  )
}

const ROW = 28 // pixels

type ListProps = {
  regions: Regions
  inside: Uint32Array
  counted: Counted
  onLook: OnLook
  visited: number | null
  onVisit: (region: Region) => void
}

function RegionList({ regions, inside, counted, onLook, visited, onVisit }: ListProps) {
  const { names, places } = regions
  const { box, first, end } = useRows(names.length, ROW)
  const visit = (row: number) => {
    const place = places.find((each) => each.row === row)
    if (place) onVisit(place)
  }
  return (
    <div ref={box} className="min-h-0 flex-1 overflow-y-auto p-1">
      <ul aria-label={t('draw.areas.list')} className="relative" style={{ height: names.length * ROW }}>
        {names.slice(first, end).map((name, index) => {
          const row = first + index
          const points = inside[row] ?? 0
          const looked = counted.none.includes(name)
          const text = countText(name, points, counted)
          return (
            <li
              key={name}
              className={`absolute inset-x-0 flex h-7 items-center gap-1 rounded-md pr-1 hover:bg-hover ${row === visited ? 'bg-hover' : ''}`}
              style={{ top: row * ROW }}
            >
              <button
                type="button"
                data-tip={t('draw.region.show')}
                aria-current={row === visited}
                onClick={() => visit(row)}
                className="flex h-7 min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-left"
              >
                <span className="min-w-0 flex-1 truncate">{name}</span>
                <span className={`tabular-nums ${text ? 'font-medium' : 'text-faint'}`}>
                  {text || t('draw.notCounted')}
                </span>
              </button>
              <span className="flex w-28 shrink-0 justify-end">
                {!points && (
                  <Button icon={looked ? Undo2 : CircleSlash2} small look="plain" onClick={() => onLook(!looked, name)}>
                    {t(looked ? 'draw.nothing.back' : 'draw.nothing.region')}
                  </Button>
                )}
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
