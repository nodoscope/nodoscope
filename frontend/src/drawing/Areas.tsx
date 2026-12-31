import { Pentagon, RectangleHorizontal } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Area } from '../api/contracts.gen'
import { drawnText } from '../canvas/fields/DrawControl'
import { t } from '../i18n'
import { toggleOverlay, useChoices } from '../store/viewer'
import { Button } from '../ui/Button'
import { Board, Floating, Names, type Pointer, spotOf } from '../viewer/Board'
import { lineFor, markLayers, outlineLayers } from '../viewer/layers'
import { bringIntoSight, useLooking } from '../viewer/looking'
import { namesIn, regionsOf } from '../viewer/names'
import { lengthOf, type Spot, scaleOf, sidesText, toFrame, toImage } from '../viewer/place'
import { boxesOf, fromCorners, objectAt, usualSize } from '../viewer/shapes'
import { AreaList } from './AreaList'
import { areaOf, middleOf, rectangle, straight } from './corners'
import { Desk, factsOf, goToPicture, Hint, NotShown, type Work } from './Desk'
import { Grips } from './Grips'
import { allDifferent, type Corner, plotsOf } from './plots'
import {
  areasOn,
  changeArea,
  imagesWith,
  inGaps,
  moveCorners,
  type Place,
  spread,
  withArea,
  withoutArea,
} from './sheets'

type Tool = 'rectangle' | 'polygon'

const REACH = 7 // pixels around a corner in which a click means that corner
const LEAST = 1 // square pixels. Anything smaller was no region

const isSame = (one: Place, other: Place | null) => one.sheet === other?.sheet && one.area === other.area
const asSpot = ([x, y]: Corner): Spot => ({ x, y })

/** Plots and other areas that the user draws on an image. */
export default function Areas({ node, from, image, base, sheets, change }: Work) {
  const { frame, view } = useLooking()
  const overlay = useChoices((choices) => choices.overlay)
  const { drawn, lost } = useMemo(() => areasOn(sheets, base), [sheets, base])
  const [wanted, setTool] = useState<Tool | null>(null)
  const tool = wanted ?? (drawn.length ? null : 'rectangle') // without any region there is nothing else to do
  const [begun, setBegun] = useState<Corner[]>([])
  const [chosen, setChosen] = useState<Place | null>(null)
  const [moving, setMoving] = useState<Corner[] | null>(null) // the chosen one, while the user moves it
  const [pointer, setPointer] = useState<{ at: Pointer; shift: boolean }>({ at: null, shift: false })
  const own = drawn.find(({ place }) => isSame(place, chosen)) ?? null
  const { pixel } = base

  // --- what is drawn ---

  const { whole, plots, boxes, regions, names } = useMemo(() => {
    const now = drawn.map((each) => {
      const corners = isSame(each.place, chosen) && moving ? moving : each.area.corners
      return { ...each, area: { ...each.area, corners } }
    })
    const all = now.flatMap(({ area, number }) => plotsOf(area, inGaps(base), number))
    const plots = fromCorners(all.map(({ corners }) => corners))
    const boxes = boxesOf(plots)
    const names = allDifferent(all.map(({ name }) => name))
    return { whole: now.map(({ area }) => area.corners), plots, boxes, regions: regionsOf(plots, boxes), names }
  }, [drawn, chosen, moving, base])

  const thickness = lineFor(view ? usualSize(boxes) * scaleOf(view) : 0)
  const lines = useMemo(() => outlineLayers(overlay ? plots : null, null, thickness), [plots, overlay, thickness])
  const corners = own ? (moving ?? own.area.corners) : null
  const mark = useMemo(
    () => (corners && overlay ? markLayers('chosen', fromCorners([corners])) : []),
    [corners, overlay],
  )

  // --- what the user draws now ---

  const spot = spotOf(pointer.at, frame)
  const under = view && spot ? toImage(view, frame, spot) : null
  const next = tool && under ? cornerAt(under, pointer.shift) : null
  const line = useMemo(() => {
    const [one, two] = begun
    const isWidth = tool === 'rectangle' && one && two && next
    const shape = isWidth ? rectangle(one, two, next, pixel) : next ? [...begun, next] : begun
    const first = begun.length ? markLayers('first', null, asSpot(begun[0] ?? [0, 0])) : []
    return shape.length > 1 && begun.length
      ? [...markLayers('begun', fromCorners([shape], !!isWidth)), ...first]
      : first
  }, [begun, tool, next, pixel])
  const layers = useMemo(() => [...lines, ...mark, ...line], [lines, mark, line])

  /** With Shift, a side goes only in steps of 45 degrees. */
  function cornerAt({ x, y }: Spot, shift: boolean): Corner {
    const last = begun.at(-1)
    const isWidth = tool === 'rectangle' && begun.length === 2
    return shift && last && !isWidth ? straight(last, [x, y], pixel) : [x, y]
  }

  function finish(found: Corner[]): boolean {
    if (found.length < 3 || areaOf(found) < LEAST) return false
    const [all, place] = withArea(sheets, base, { corners: found }, drawn.at(-1)?.everywhere ?? false)
    change(all)
    setBegun([])
    setTool(null)
    setChosen(place)
    return true
  }

  function click(at: Spot, shift: boolean) {
    if (!view) return
    if (!overlay) toggleOverlay()
    const place = toImage(view, frame, at)
    if (!tool) {
      const outlines = fromCorners(whole)
      setChosen(drawn[objectAt(outlines, boxesOf(outlines), place.x, place.y)]?.place ?? null)
      return
    }
    const corner = cornerAt(place, shift)
    const isAt = (other: Corner | undefined) =>
      !!other && Math.hypot(other[0] - place.x, other[1] - place.y) * scaleOf(view) <= REACH
    const [one, two] = begun
    if (tool === 'rectangle' && one && two) finish(rectangle(one, two, corner, pixel))
    else if (tool === 'polygon' && begun.length > 2 && (isAt(one) || isAt(begun.at(-1)))) finish(begun)
    else if (!isAt(begun.at(-1))) setBegun([...begun, corner])
  }

  // --- keys ---

  const back = begun.length ? () => setBegun(begun.slice(0, -1)) : null

  function remove() {
    if (!own) return
    change(withoutArea(sheets, own.place))
    setChosen(null)
  }

  /** What a key means here, or null if it means nothing. */
  function meaning(event: KeyboardEvent): (() => void) | null {
    const target = event.target instanceof Element ? event.target : null
    if (target?.closest('input, textarea, select') || document.querySelector('dialog[open], [role=menu]')) return null
    const undoes = event.key.toLowerCase() === 'z' && (event.ctrlKey || event.metaKey) && !event.shiftKey
    if (undoes) return back
    if (event.key === 'Escape') {
      if (begun.length) return () => setBegun([])
      if (tool && drawn.length) return () => setTool(null)
      return own && (() => setChosen(null))
    }
    // A corner with the focus is removed alone.
    if (!target?.closest('.viewer') || target.closest('[data-grip=corner]')) return null
    if (event.key === 'Backspace' && back) return back
    return event.key === 'Delete' && own && !begun.length ? remove : null
  }

  // Before everybody else hears them: Escape would leave the wide viewer, and Ctrl+Z would undo what was finished before.
  const listener = useRef(meaning)
  listener.current = meaning
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      const found = listener.current(event)
      if (!found) return
      event.preventDefault()
      found()
    }
    window.addEventListener('keydown', press, true)
    return () => window.removeEventListener('keydown', press, true)
  }, [])

  function take(next: Tool) {
    setBegun([])
    setChosen(null)
    setTool(tool === next ? null : next)
    if (tool !== next) goToPicture()
  }

  function show({ area, place }: (typeof drawn)[number]) {
    setTool(null)
    setBegun([])
    setChosen(isSame(place, chosen) ? null : place)
    const [left = 0, top = 0, right = 0, bottom = 0] = boxesOf(fromCorners([area.corners]))
    bringIntoSight(asSpot(middleOf(area.corners)), Math.max(right - left, bottom - top))
  }

  const changeOwn = (how: (old: Area) => Area, merge?: string) =>
    own && change(changeArea(sheets, own.place, how), merge && `${node}.${own.place.sheet}.${own.place.area}.${merge}`)

  // --- the page ---

  /** The grip in the middle would cover the name of a plot. */
  function besideGrip<T extends Spot>(names: T[]): T[] {
    if (!corners || tool || !view) return names
    const { x, y } = toFrame(view, frame, asSpot(middleOf(corners)))
    return names.map((name) => (Math.abs(name.x - x) < 30 && Math.abs(name.y - y) < 20 ? { ...name, y: y + 25 } : name))
  }

  const [one, two] = begun
  const last = begun.at(-1)
  const facts = factsOf(drawn.length ? drawnText('areas', [{ areas: drawn.map(({ area }) => area) }]) : null, base)
  return (
    <Desk
      from={from}
      image={image}
      back={back}
      facts={facts}
      bar={
        <>
          <Button
            icon={RectangleHorizontal}
            small
            aria-pressed={tool === 'rectangle'}
            tip={t('draw.rectangle.tip')}
            onClick={() => take('rectangle')}
          >
            {t('draw.rectangle')}
          </Button>
          <Button
            icon={Pentagon}
            small
            aria-pressed={tool === 'polygon'}
            tip={t('draw.polygon.tip')}
            onClick={() => take('polygon')}
          >
            {t('draw.polygon')}
          </Button>
        </>
      }
      picture={
        <Board
          size={base}
          pixel={pixel}
          image={image}
          label={facts}
          layers={layers}
          pointer={pointer.at}
          onPointer={(at, shift) => setPointer({ at, shift })}
          onClick={click}
          onEnter={() => tool === 'polygon' && finish(begun)}
          drawing
          cursor={tool ? 'cursor-crosshair' : 'cursor-grab'}
        >
          {overlay && view && <Names names={besideGrip(namesIn(plots, regions, names, view, frame))} />}
          {own && !tool && overlay && (
            <Grips
              corners={own.area.corners}
              moving={moving}
              divided={!!own.area.plots}
              pixel={pixel}
              onMove={setMoving}
              onDrop={(found, small) => {
                setMoving(null)
                change(moveCorners(sheets, base, own.place, found), small ? `${node}.move` : undefined)
              }}
            />
          )}
          {last && next && view && (
            <Floating at={toFrame(view, frame, asSpot(next))} frame={frame}>
              <strong className="tabular-nums">
                {tool === 'rectangle' && one && two
                  ? sidesText(rectangle(one, two, next, pixel), pixel)
                  : lengthOf(asSpot(last), asSpot(next), pixel)}
              </strong>
            </Floating>
          )}
          {tool && <Hint text={hintFor(tool, begun.length)} pointer={spot} />}
        </Board>
      }
    >
      <NotShown lost={lost} sheets={sheets} base={base} change={change} />
      <AreaList
        base={base}
        elsewhere={imagesWith(sheets, base) > (lost.length ? 1 : 0)}
        drawn={drawn}
        chosen={own}
        onChoose={show}
        onChange={changeOwn}
        onSpread={(everywhere) => {
          if (!own) return
          const [all, place] = spread(sheets, base, own.place, everywhere)
          change(all)
          setChosen(place)
        }}
        onRemove={() => {
          remove()
          goToPicture() // its button has gone
        }}
      />
    </Desk>
  )
}

/** What to do next, when there are so many corners already. */
const hintFor = (tool: Tool, corners: number): string =>
  tool === 'rectangle'
    ? t(`draw.rectangle.${Math.min(corners, 2) as 0 | 1 | 2}`)
    : t(corners > 2 ? 'draw.polygon.last' : corners ? 'draw.polygon.next' : 'draw.polygon.first')
