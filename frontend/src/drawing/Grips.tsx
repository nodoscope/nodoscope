import { Move } from 'lucide-react'
import { type KeyboardEvent, type PointerEvent, useEffect, useRef, useState, type WheelEvent } from 'react'
import type { PixelSize } from '../api/contracts.gen'
import { t } from '../i18n'
import { useLooking } from '../viewer/looking'
import { scaleOf, toFrame, toImage } from '../viewer/place'
import { type Grip, halfway, isRectangle, middleOf, moved } from './corners'
import type { Corner } from './plots'

type Props = {
  corners: Corner[]
  /** Where they are during a movement */
  moving: Corner[] | null
  divided: boolean
  pixel: PixelSize | null
  /** null: the movement was given up */
  onMove: (corners: Corner[] | null) => void
  /** `small`: one step of several, with the keyboard */
  onDrop: (corners: Corner[], small: boolean) => void
}

const ROOM = 44 // pixels. A shorter side has no room for a grip of its own
const ARROWS: Record<string, Corner> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }

/** The chosen region can be changed with the pointer, or with the arrow keys. */
export function Grips({ corners, moving, divided, pixel, onMove, onDrop }: Props) {
  const { view, frame } = useLooking()
  const [held, setHeld] = useState<Grip | null>(null)
  const drag = useRef<{ from: Corner; now: Corner[] | null } | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const wanted = useRef<number | null>(null) // the corner that gets the focus next

  useEffect(() => {
    if (wanted.current === null) return
    box.current?.querySelector<HTMLElement>(`[data-grip=corner][data-at="${wanted.current}"]`)?.focus()
    wanted.current = null
  })

  if (!view) return null
  const scale = scaleOf(view)
  const kind = divided || isRectangle(corners, pixel) ? 'side' : 'more'
  const now = moving ?? corners
  // While one more corner is on its way, the corners after it have other numbers.
  const cornerAt = (at: number) => now[held?.kind === 'more' && moving && at > held.at ? at + 1 : at] ?? [0, 0]
  const places = corners.map((_, at) => cornerAt(at))
  const sides = places.map(([x, y], at) => {
    const [nextX, nextY] = places[(at + 1) % places.length] ?? [x, y]
    return Math.hypot(nextX - x, nextY - y) * scale
  })
  const grips: { grip: Grip; place: Corner }[] = [
    ...(Math.min(...sides) >= ROOM ? [{ grip: { kind: 'all' as const, at: 0 }, place: middleOf(now) }] : []),
    ...places.map((place, at) => ({ grip: { kind: 'corner' as const, at }, place })),
    ...places.flatMap((_, at) => {
      const isHeld = held?.kind === 'more' && held.at === at && moving
      if ((sides[at] ?? 0) < ROOM && !isHeld) return []
      return [{ grip: { kind, at } as Grip, place: isHeld ? (now[at + 1] ?? [0, 0]) : halfway(places, at) }]
    }),
  ]

  const placeOf = (event: PointerEvent): Corner => {
    const { left = 0, top = 0 } = event.currentTarget.closest('.picture')?.getBoundingClientRect() ?? {}
    const { x, y } = toImage(view, frame, { x: event.clientX - left, y: event.clientY - top })
    return [x, y]
  }
  function take(event: PointerEvent, grip: Grip) {
    event.stopPropagation() // the picture would take it for a click
    if (event.button) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { from: placeOf(event), now: null }
    setHeld(grip)
  }
  function pull(event: PointerEvent, grip: Grip) {
    if (!drag.current) return
    const [[x, y], [fromX, fromY]] = [placeOf(event), drag.current.from]
    drag.current.now = moved(grip, corners, [x - fromX, y - fromY], pixel)
    onMove(drag.current.now)
  }
  function release(event: PointerEvent, grip: Grip) {
    event.stopPropagation()
    // A click on a small one gives a corner that can be moved next.
    const found = drag.current?.now ?? (grip.kind === 'more' ? moved(grip, corners, [0, 0], pixel) : null)
    if (drag.current && found) onDrop(found, false)
    drag.current = null
    setHeld(null)
  }
  function giveUp() {
    drag.current = null
    setHeld(null)
    onMove(null)
  }
  function press(event: KeyboardEvent, grip: Grip) {
    const step = ARROWS[event.key]
    const far = (event.shiftKey ? 10 : 1) / scale
    if (step) onDrop(moved(grip, corners, [step[0] * far, step[1] * far], pixel), true)
    else if (grip.kind !== 'corner' || kind !== 'more') return
    else if (event.key === 'Enter') {
      wanted.current = grip.at + 1
      onDrop(moved({ kind: 'more', at: grip.at }, corners, [0, 0], pixel), false)
    } else if ((event.key === 'Delete' || event.key === 'Backspace') && corners.length > 3) {
      wanted.current = Math.min(grip.at, corners.length - 2)
      onDrop(
        corners.filter((_, at) => at !== grip.at),
        false,
      )
    } else return
    event.preventDefault()
    event.stopPropagation()
  }
  /** Who wants to place a corner exactly comes closer with the pointer on it. */
  function zoom(event: WheelEvent) {
    const canvas = event.currentTarget.closest('.picture')?.querySelector('canvas')
    canvas?.dispatchEvent(new globalThis.WheelEvent('wheel', event.nativeEvent))
  }

  return (
    <div ref={box}>
      {grips.map(({ grip, place: [x, y] }) => {
        const at = toFrame(view, frame, { x, y })
        const more = grip.kind === 'corner' && kind === 'more'
        return (
          <button
            key={`${grip.kind} ${grip.at}`}
            type="button"
            data-grip={grip.kind}
            data-at={grip.at}
            tabIndex={grip.kind === 'more' ? -1 : 0} // Enter on a corner does the same
            aria-label={t(`draw.grip.${grip.kind}`, { n: grip.at + 1 })}
            aria-description={t(more ? 'draw.grip.how.more' : 'draw.grip.how')}
            data-tip={grip.kind === 'corner' ? undefined : t(`draw.grip.${grip.kind}`, { n: grip.at + 1 })}
            className="grip"
            style={{ transform: `translate(${at.x}px, ${at.y}px) translate(-50%, -50%)` }}
            onPointerDown={(event) => take(event, grip)}
            onPointerMove={(event) => pull(event, grip)}
            onPointerUp={(event) => release(event, grip)}
            onPointerCancel={giveUp}
            onKeyDown={(event) => press(event, grip)}
            onWheel={zoom}
          >
            {grip.kind === 'all' && <Move size={14} aria-hidden="true" />}
          </button>
        )
      })}
    </div>
  )
}
