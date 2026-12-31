import { type ReactNode, useId, useRef, useState } from 'react'

type Target = { popoverTarget: string; 'aria-expanded': boolean; 'aria-haspopup': 'dialog' }

type Props = {
  /** Has to use these properties, so that the browser knows what it opens */
  button: (target: Target) => ReactNode
  label: string
  width: number
  children: (close: () => void) => ReactNode
}

const [GAP, EDGE] = [4, 8] // pixels to the button and to the edge of the window

/** A small window next to a button. The browser itself closes it with Escape or a click beside it. */
export function Popover({ button, label, width, children }: Props) {
  const id = useId()
  const box = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)

  function place() {
    const element = box.current
    const rect = document.querySelector(`[popovertarget="${CSS.escape(id)}"]`)?.getBoundingClientRect()
    if (!element || !rect) return
    const left = Math.min(Math.max(EDGE, rect.right - width), innerWidth - width - EDGE)
    const [above, below] = [rect.top - GAP - EDGE, innerHeight - rect.bottom - GAP - EDGE]
    const under = below > 320 || below > above
    Object.assign(element.style, {
      left: `${left}px`,
      top: under ? `${rect.bottom + GAP}px` : 'auto',
      bottom: under ? 'auto' : `${innerHeight - rect.top + GAP}px`,
      maxHeight: `${under ? below : above}px`,
    })
  }

  return (
    <>
      {button({ popoverTarget: id, 'aria-expanded': open, 'aria-haspopup': 'dialog' })}
      <div
        ref={box}
        id={id}
        popover="auto"
        role="dialog"
        aria-label={label}
        onBeforeToggle={(event) => event.newState === 'open' && place()}
        onToggle={(event) => setOpen(event.newState === 'open')}
        className="fixed m-0 flex-col overflow-hidden rounded-lg border border-line bg-panel p-0 text-ink shadow-pop open:flex"
        style={{ width, right: 'auto' }}
      >
        {open && children(() => box.current?.hidePopover())}
      </div>
    </>
  )
}
