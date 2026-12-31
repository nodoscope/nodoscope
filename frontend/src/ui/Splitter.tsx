import type { KeyboardEvent, PointerEvent } from 'react'

type Props = {
  label: string
  /** The edge between a left and a right part is upright */
  upright: boolean
  value: number
  least: number
  most: number
  step: number
  /** The value that belongs to a place in the window */
  valueAt: (at: { x: number; y: number }) => number
  onChange: (value: number) => void
}

/** The edge between two parts of the page. It can be moved with the pointer and with the arrow keys. */
export function Splitter({ label, upright, value, least, most, step, valueAt, onChange }: Props) {
  const move = (to: number) => onChange(Math.min(most, Math.max(least, to)))
  function drag(event: PointerEvent) {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) move(valueAt({ x: event.clientX, y: event.clientY }))
  }
  function press(event: KeyboardEvent) {
    const { left, top } = event.currentTarget.getBoundingClientRect()
    // Moves the edge in the direction of the arrow, whichever part the value belongs to.
    const grows = upright ? valueAt({ x: left + 100, y: top }) > valueAt({ x: left, y: top }) : true
    const direction = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key]
    if (!direction || upright !== /Left|Right/.test(event.key)) return
    event.preventDefault()
    event.stopPropagation()
    move(value + direction * step * (grows ? 1 : -1))
  }
  return (
    // biome-ignore lint/a11y/useSemanticElements: a line can't be moved
    <div
      role="separator"
      tabIndex={0}
      aria-label={label}
      aria-orientation={upright ? 'vertical' : 'horizontal'}
      aria-valuenow={Math.round(value * 100) / 100}
      aria-valuemin={least}
      aria-valuemax={most}
      onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
      onPointerMove={drag}
      onKeyDown={press}
      className={`relative z-10 shrink-0 touch-none bg-line outline-offset-0 transition-colors hover:bg-brand focus-visible:bg-brand ${
        upright ? 'w-px cursor-col-resize' : 'h-px cursor-row-resize'
      }`}
    >
      {/* A larger place to grab */}
      <span className={`absolute ${upright ? '-inset-x-1 inset-y-0' : 'inset-x-0 -inset-y-1'}`} />
    </div>
  )
}
