import { useEffect, useRef, useState } from 'react'

// One tooltip for the whole page. Any element gets one with data-tip="text", and data-keys="Ctrl+Z" for its shortcut.
// `singleKeys`: a shortcut such as "N" works, and so it is shown.

const DELAY = 450
const GAP = 8

type Tip = { text: string; keys: string; rect: DOMRect }

export function TipLayer({ singleKeys }: { singleKeys: boolean }) {
  const [tip, setTip] = useState<Tip | null>(null)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let timer = 0
    let owner: Element | null = null
    const hide = () => {
      clearTimeout(timer)
      owner = null
      setTip(null)
    }
    const show = (event: Event) => {
      const target = event.target instanceof Element ? event.target.closest('[data-tip]') : null
      if (target === owner) return
      hide()
      if (!target || (event.type === 'focusin' && !target.matches(':focus-visible'))) return
      owner = target
      timer = window.setTimeout(() => {
        const text = target.getAttribute('data-tip')
        if (target.isConnected && text) {
          setTip({ text, keys: target.getAttribute('data-keys') ?? '', rect: target.getBoundingClientRect() })
        }
      }, DELAY)
    }
    const ways = [
      ['pointerover', show],
      ['focusin', show],
      ['focusout', hide],
      ['pointerdown', hide],
      ['keydown', hide],
      ['wheel', hide],
    ] as const
    for (const [name, listener] of ways) document.addEventListener(name, listener, { capture: true, passive: true })
    return () => {
      clearTimeout(timer)
      for (const [name, listener] of ways) document.removeEventListener(name, listener, { capture: true })
    }
  }, [])

  // Below the element, or above it if there is no room.
  useEffect(() => {
    const element = box.current
    if (!tip || !element) return
    element.showPopover() // above everything, also above a dialog
    const { width, height } = element.getBoundingClientRect()
    const { rect } = tip
    const below = rect.bottom + GAP + height < innerHeight
    const left = Math.min(Math.max(GAP, rect.left + rect.width / 2 - width / 2), innerWidth - width - GAP)
    element.style.left = `${left}px`
    element.style.top = `${below ? rect.bottom + GAP : rect.top - GAP - height}px`
    element.style.opacity = '1'
  }, [tip])

  if (!tip) return null
  return (
    <div
      ref={box}
      role="tooltip"
      popover="manual"
      key={tip.text}
      className="pointer-events-none fixed inset-auto max-w-72 whitespace-pre-line rounded-md bg-ink px-2 py-1 text-canvas text-xs opacity-0 shadow-pop"
    >
      {tip.text}
      {tip.keys.length > (singleKeys ? 0 : 1) && <span className="ml-2 opacity-60">{tip.keys}</span>}
    </div>
  )
}
