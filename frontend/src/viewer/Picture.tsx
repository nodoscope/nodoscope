import type { Layer } from '@deck.gl/core'
import { type ReactNode, useEffect, useMemo, useState } from 'react'
import type { Look } from '../api/artifacts'
import type { PixelSize, Pyramid } from '../api/contracts.gen'
import { count as counted, t } from '../i18n'
import { choose, useChoices } from '../store/viewer'
import { Board, Floating, Names, type Pointer, spotOf } from './Board'
import { CROWD_CSS } from './colours'
import type { Found } from './found'
import { markLayers, rulerLayers } from './layers'
import { bringIntoSight, useLooking } from './looking'
import { namesIn, regionsOf } from './names'
import { lengthOf, type Size, type Spot, scaleOf, toFrame, toImage } from './place'
import { nearest, objectAt, only, type Skip } from './shapes'
import { type Things, useLayers, useThings } from './things'

type Props = {
  size: Size
  pixel: PixelSize | null
  image: { id: string; about: Pyramid; look?: Look } | null
  labels: { id: string; about: Pyramid; look?: Look } | null
  /** Objects, or regions. These have names, and are filled if their colours mean something */
  objects: Things | null
  /** What was counted in the regions */
  inside: { id: string; count: number } | null
  /** What it shows, for people who can't see it */
  label: string
  /** A finished picture, such as a chart. Its pixels have no size in the real world */
  plain: boolean
  /** About the object under the pointer */
  tip: (id: string, row: number) => ReactNode
}

const REACH = 7 // pixels around the pointer in which a dot is found
const NOTHING: Layer[] = []

/** The image with everything that was found in it. This part of the page is loaded when it is needed first. */
export default function Picture({ size, pixel, image, labels, objects, inside, label, plain, tip }: Props) {
  const { overlay, hidden, chosen, measuring: wantsRuler } = useChoices()
  const measuring = wantsRuler && !plain
  const { frame, view, goal } = useLooking()
  const [pointer, setPointer] = useState<Pointer>(null)
  const [ruler, setRuler] = useState<{ from: Spot; to: Spot | null } | null>(null) // on the image

  useEffect(() => {
    if (!measuring) setRuler(null)
  }, [measuring])

  // --- what was found ---

  const things = useThings(overlay ? objects : null, size, frame, view, goal)
  const { found, trouble, detail, square } = things

  const skip = useMemo((): Skip | undefined => {
    const { groups, groupOf } = found?.colours ?? {}
    const gone = groups?.map(({ name }) => hidden.includes(name))
    return gone?.includes(true) ? (row: number) => gone[groupOf?.[row] ?? 0] ?? false : undefined
  }, [found, hidden])

  // Which region an object is in matters only if some of the regions are hidden.
  const wanted = overlay && inside ? { ...inside, column: null, named: !!skip } : null
  const contents = useThings(wanted, size, frame, view, goal)
  const skipContents = useMemo((): Skip | undefined => {
    const regionOf = contents.found?.names
    if (!skip || !regionOf) return undefined
    const gone = new Set(found?.names?.filter((_, row) => skip(row)))
    return (row: number) => gone.has(regionOf[row] ?? '')
  }, [skip, found, contents.found])

  // --- layers ---

  const below = useLayers('counted ', contents, size, view, skipContents)
  const above = useLayers('', things, size, view, skip)

  const regions = useMemo(() => (found?.outlines && found.boxes ? regionsOf(found.outlines, found.boxes) : []), [found])
  const names =
    found?.outlines && found.names && view && detail === 'outlines'
      ? namesIn(found.outlines, regions, found.names, view, frame, skip)
      : []

  /** The row of the object at a point of the window, or -1. */
  const rowBelow = (spot: Spot) =>
    found && view ? rowAt(found, toImage(view, frame, spot), REACH / scaleOf(view), square > 0, skip) : -1
  const spot = spotOf(pointer, frame)
  const at = view && spot && toImage(view, frame, spot)
  const row = spot && !measuring ? rowBelow(spot) : -1
  const picked = found && chosen?.id === found.id ? chosen.row : -1

  const marks = useMemo(() => {
    const mark = (name: string, row: number) => {
      if (!found || row < 0) return []
      const outlines = found.outlines && only(found.outlines, (each) => each === row)
      return markLayers(name, outlines, middleOf(found, row))
    }
    return [...mark('chosen', picked), ...mark('pointed', row === picked ? -1 : row)]
  }, [found, row, picked])

  const end = ruler && (ruler.to ?? at)
  const [toX, toY] = [end?.x, end?.y]
  const line = useMemo(
    () => (ruler && toX !== undefined && toY !== undefined ? rulerLayers(ruler.from, { x: toX, y: toY }) : []),
    [ruler, toX, toY],
  )
  const within = inside ? below.layers : NOTHING
  const layers = useMemo(
    () => [...above.insides, ...within, ...above.layers, ...marks, ...line],
    [above.insides, within, above.layers, marks, line],
  )
  const most = above.density?.most || below.density?.most

  // --- the table chose an object ---

  // biome-ignore lint/correctness/useExhaustiveDependencies: only another choice moves the picture
  useEffect(() => {
    if (!found || chosen?.from !== 'table' || chosen.id !== found.id) return
    const spot = middleOf(found, chosen.row)
    if (!spot) return
    const usual = Math.sqrt((size.width * size.height) / Math.max(1, found.points.length / 2)) / 2
    bringIntoSight(spot, sizeOfRow(found, chosen.row) ?? usual)
  }, [chosen, found?.id])

  function click(to: Spot) {
    if (measuring && view) {
      const spot = toImage(view, frame, to)
      setRuler(!ruler || ruler.to ? { from: spot, to: null } : { ...ruler, to: spot })
    } else if (found) {
      const hit = rowBelow(to) // not `row`: a finger touches the picture without a movement before
      choose(hit < 0 ? null : { id: found.id, row: hit, from: 'picture' })
    }
  }

  return (
    <Board
      size={size}
      pixel={pixel}
      image={image}
      labels={overlay ? labels : null}
      label={label}
      plain={plain}
      layers={layers}
      trouble={(trouble ?? contents.trouble)?.message}
      pointer={pointer}
      onPointer={setPointer}
      onClick={click}
      cursor={measuring || row >= 0 ? 'cursor-crosshair' : 'cursor-grab'}
      scales={most ? <CrowdScale most={most} /> : null}
    >
      <Names names={names} />
      {found && spot && row >= 0 && (
        <Floating at={spot} frame={frame}>
          {tip(found.id, row)}
        </Floating>
      )}
      {ruler && end && view && (
        <Floating at={toFrame(view, frame, end)} frame={frame}>
          <strong className="tabular-nums">{lengthOf(ruler.from, end, pixel)}</strong>
        </Floating>
      )}
    </Board>
  )
}

function rowAt(found: Found, at: Spot, reach: number, crowd: boolean, skip?: (row: number) => boolean): number {
  if (found.outlines && found.boxes) return objectAt(found.outlines, found.boxes, at.x, at.y, skip)
  return crowd ? -1 : nearest(found.points, at.x, at.y, reach, skip)
}

function middleOf({ points }: Found, row: number): Spot | null {
  const [x, y] = [points[2 * row] ?? Number.NaN, points[2 * row + 1] ?? Number.NaN]
  return Number.isNaN(x) ? null : { x, y }
}

/** The longer side of an object, if its outline is loaded. */
function sizeOfRow({ outlines, boxes }: Found, row: number): number | null {
  const ring = outlines?.rows.indexOf(row) ?? -1
  if (ring < 0 || !boxes) return null
  const [left = 0, top = 0, right = 0, bottom = 0] = boxes.subarray(4 * ring, 4 * ring + 4)
  return Math.max(right - left, bottom - top, 1)
}

/** What the strongest colour of the squares means. */
function CrowdScale({ most }: { most: number }) {
  return (
    <div
      data-tip={t('viewer.crowd.hint')}
      className="pointer-events-auto rounded bg-black/60 px-2 pt-0.5 pb-1.5 text-center text-white text-xs"
    >
      {counted('viewer.crowd', most)}
      <div className="h-1.5 rounded-sm forced-color-adjust-none" style={{ background: CROWD_CSS }} />
    </div>
  )
}
