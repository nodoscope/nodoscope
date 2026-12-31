import type { Layer } from '@deck.gl/core'
import { Plus } from 'lucide-react'
import { type KeyboardEvent, type PointerEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import type { Look } from '../api/artifacts'
import { explain } from '../api/ask'
import type { PixelSize, Pyramid } from '../api/contracts.gen'
import { t } from '../i18n'
import { usesKeys } from '../ui/focus'
import { sheetLayer, tiles } from './layers'
import { lookAt, setFrame, setImage, useLooking } from './looking'
import { earthText, onEarth, type Size, type Spot, scaleBar, scaleOf, toImage } from './place'
import { draw, enter } from './stage'

/** Where the user points at, in pixels of the window. 'middle': with the keyboard, at the cross. */
export type Pointer = Spot | 'middle' | null

export const spotOf = (pointer: Pointer, { width, height }: Size): Spot | null =>
  pointer === 'middle' ? { x: width / 2, y: height / 2 } : pointer

type Props = {
  size: Size
  pixel: PixelSize | null
  image: { id: string; about: Pyramid; look?: Look } | null
  labels?: { id: string; about: Pyramid; look?: Look } | null
  /** What it shows, for people who can't see it */
  label: string
  /** A finished picture, such as a chart. Its pixels have no size in the real world */
  plain?: boolean
  /** What lies on the image, from the lowest to the highest */
  layers: Layer[]
  /** Why something is missing on it */
  trouble?: string | null
  pointer: Pointer
  onPointer: (at: Pointer, shift: boolean) => void
  onClick: (at: Spot, shift: boolean) => void
  /** The user draws, so each click counts, and everything works with the keyboard too */
  drawing?: boolean
  /** Enter, when the user doesn't point with the keyboard. True if it meant something */
  onEnter?: () => boolean
  cursor?: string
  /** Beside the scale bar */
  scales?: ReactNode
  children?: ReactNode
}

const CLICK = 4 // pixels that the pointer may move during a click
const STRIDE = 4 // pixels of the window that an arrow key moves the picture while the user draws, and ten times as many with Shift
const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
}

/** An image that the user can move and zoom, and what lies on it. */
export function Board(props: Props) {
  const { size, pixel, image, labels = null, label, plain = false, layers, pointer, drawing = false } = props
  const { onPointer, onClick, onEnter, cursor = 'cursor-grab', scales, children } = props
  const home = useRef<HTMLDivElement>(null)
  const { frame, view } = useLooking()
  const [broken, setBroken] = useState<string | null>(null)

  useEffect(() => {
    const element = home.current
    if (!element) return
    const leave = enter(element, drawing)
    const measure = () => setFrame({ width: element.clientWidth, height: element.clientHeight })
    measure() // the first key may come before the browser says it
    const watcher = new ResizeObserver(measure)
    watcher.observe(element)
    return () => {
      watcher.disconnect()
      leave()
    }
  }, [drawing])

  useEffect(() => setImage(size), [size])
  // biome-ignore lint/correctness/useExhaustiveDependencies: another picture may work again
  useEffect(() => setBroken(null), [image?.id, labels?.id])

  const below = useMemo(() => {
    const onTrouble = (problem: unknown) => setBroken(explain(problem).message)
    return [
      ...(image ? tiles('image', { ...image, onTrouble }) : [sheetLayer(size)]),
      ...(labels ? tiles('labels', { ...labels, onTrouble }) : []),
    ]
  }, [image, labels, size])
  useEffect(() => draw([...below, ...layers]), [below, layers])
  useEffect(() => () => draw([]), [])

  // --- the pointer ---

  const pressed = useRef<Spot | null>(null)
  const place = (event: PointerEvent): Spot => {
    const { left, top } = event.currentTarget.getBoundingClientRect()
    return { x: event.clientX - left, y: event.clientY - top }
  }
  function click(event: PointerEvent) {
    const [from, to] = [pressed.current, place(event)]
    pressed.current = null
    if (from && view && Math.hypot(to.x - from.x, to.y - from.y) <= CLICK) onClick(to, event.shiftKey)
  }

  // --- the same with the keyboard: the picture moves below the cross in the middle ---

  const onCanvas = (event: { target: EventTarget }) => event.target instanceof HTMLCanvasElement
  function press(event: KeyboardEvent) {
    const { view } = useLooking.getState() // a key that is held down is quicker than the page
    if (!drawing || !view || !onCanvas(event)) return
    const step = ARROWS[event.key]
    if (step) {
      event.preventDefault()
      if (pointer !== 'middle') onPointer('middle', false)
      const far = ((event.shiftKey ? 10 : 1) * STRIDE) / scaleOf(view)
      lookAt({ ...view, x: view.x + step[0] * far, y: view.y + step[1] * far })
    } else if (event.key === 'Enter') {
      event.preventDefault()
      const middle = spotOf('middle', frame)
      if (pointer === 'middle' && middle) onClick(middle, event.shiftKey)
      else if (!onEnter?.()) onPointer('middle', false)
    }
  }

  const problem = broken ?? props.trouble
  const spot = spotOf(pointer, frame)
  const earth = spot && view && image?.about.places && onEarth(image.about.places, size, toImage(view, frame, spot))
  return (
    // biome-ignore lint/a11y/useSemanticElements: a fieldset is for forms
    <div
      ref={home}
      role="group"
      aria-label={label}
      className={`picture relative min-h-0 flex-1 touch-none overflow-hidden ${cursor}`}
      onPointerDown={(event) => {
        pressed.current = event.button === 0 ? place(event) : null
      }}
      onPointerMove={(event) => onPointer(event.buttons ? null : place(event), event.shiftKey)}
      onPointerLeave={() => onPointer(null, false)}
      onPointerUp={click}
      onKeyDown={press}
      onFocus={(event) => drawing && usesKeys() && onCanvas(event) && onPointer('middle', false)}
      onBlur={(event) => onCanvas(event) && pointer === 'middle' && onPointer(null, false)}
    >
      {problem && (
        <p role="alert" className="absolute inset-x-2 top-2 z-10 rounded-md bg-black/75 px-2.5 py-1.5 text-white">
          {problem}
        </p>
      )}
      {children}
      {pointer === 'middle' && (
        <Plus
          size={30}
          strokeWidth={1.5}
          aria-hidden="true"
          className="pointer-events-none absolute top-1/2 left-1/2 -translate-1/2 text-white drop-shadow-[0_0_1.5px_black]"
        />
      )}
      {earth && (
        <div className="pointer-events-none absolute right-2 bottom-2 rounded bg-black/60 px-2 py-0.5 text-white text-xs tabular-nums">
          {earthText(earth)}
        </div>
      )}
      {view && (
        <div className="pointer-events-none absolute bottom-2 left-2 flex items-end gap-2">
          {!plain && <ScaleBar bar={scaleBar(view, pixel, Math.min(140, frame.width / 3))} known={!!pixel} />}
          {scales}
        </div>
      )}
    </div>
  )
}

function ScaleBar({ bar, known }: { bar: { width: number; text: string }; known: boolean }) {
  return (
    <div
      data-tip={known ? undefined : t('viewer.noScale')}
      className="pointer-events-auto rounded bg-black/60 px-2 pt-0.5 pb-1.5 text-center text-white text-xs"
      style={{ minWidth: bar.width + 16 }}
    >
      {bar.text}
      <div className="mx-auto h-1.5 border-white border-x-2 border-b-2" style={{ width: bar.width }} />
    </div>
  )
}

/** Names on the image. The table has them too, for people who can't see them here. */
export const Names = ({ names }: { names: ({ row: number; text: string } & Spot)[] }) =>
  names.map(({ row, text, x, y }) => (
    <span
      key={row}
      aria-hidden="true"
      className="pointer-events-none absolute top-0 left-0 whitespace-nowrap rounded bg-black/60 px-1.5 text-white text-xs"
      style={{ transform: `translate(${x}px, ${y}px) translate(-50%, -50%)` }}
    >
      {text}
    </span>
  ))

/** Next to a point of the picture, on the side with more room. */
export function Floating({ at, frame, children }: { at: Spot; frame: Size; children: ReactNode }) {
  const [right, low] = [at.x > frame.width / 2, at.y > frame.height / 2]
  return (
    <div
      className="pointer-events-none absolute z-10 max-w-64 rounded-md bg-black/80 px-2 py-1 text-white text-xs"
      style={{
        [right ? 'right' : 'left']: right ? frame.width - at.x + 12 : at.x + 14,
        [low ? 'bottom' : 'top']: low ? frame.height - at.y + 10 : at.y + 14,
      }}
    >
      {children}
    </div>
  )
}
