import type { LucideIcon } from 'lucide-react'
import { Check } from 'lucide-react'
import { type KeyboardEvent, type ReactNode, useEffect, useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { create } from 'zustand'

export type MenuEntry =
  | 'line'
  | {
      label: string
      icon?: LucideIcon
      keys?: string
      checked?: boolean
      danger?: boolean
      disabled?: boolean
      pick?: () => void
      /** Another menu that takes the place of this one */
      more?: () => MenuEntry[]
    }
  /** Anything else, for example a row of colours. It gets a function that closes the menu. */
  | { show: (close: () => void) => ReactNode }

type Open = { x: number; y: number; entries: MenuEntry[]; label: string }

const PAUSE = 700 // milliseconds after which a letter begins a new word

const useMenu = create<{ open: Open | null }>()(() => ({ open: null }))

/** Shows a menu at a point of the window. Only one is open at a time. */
export function openMenu(at: { x: number; y: number }, entries: MenuEntry[], label: string) {
  useMenu.setState({ open: { ...at, entries, label } })
}

/** Shows a menu below a button. */
export function menuBelow(button: Element, entries: MenuEntry[], label: string) {
  const { left, bottom } = button.getBoundingClientRect()
  openMenu({ x: left, y: bottom + 4 }, entries, label)
}

const close = () => useMenu.setState({ open: null })

/** `singleKeys`: a shortcut such as "N" works, and so it is shown. */
export function MenuLayer({ singleKeys }: { singleKeys: boolean }) {
  const { open } = useMenu()
  if (!open) return null
  const place = `${open.x} ${open.y} ${open.label}`
  return createPortal(<MenuBox key={place} {...open} singleKeys={singleKeys} />, document.body)
}

function MenuBox({ x, y, entries, label, singleKeys }: Open & { singleKeys: boolean }) {
  const box = useRef<HTMLDivElement>(null)
  const typed = useRef({ text: '', at: 0 })

  useEffect(() => {
    const before = document.activeElement
    box.current?.querySelector<HTMLElement>('[role^=menuitem]:not(:disabled)')?.focus({ preventScroll: true })
    const outside = (event: Event) => {
      if (!box.current?.contains(event.target as Element)) close()
    }
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('wheel', outside, true)
    window.addEventListener('blur', close)
    return () => {
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('wheel', outside, true)
      window.removeEventListener('blur', close)
      // What was picked may have moved the focus already, for example into a dialog.
      const lost = !document.activeElement || document.activeElement === document.body
      if (lost && before instanceof HTMLElement) before.focus({ preventScroll: true })
    }
  }, [])

  // Stay inside the window.
  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    const { width, height } = element.getBoundingClientRect()
    element.style.left = `${Math.max(4, Math.min(x, innerWidth - width - 4))}px`
    element.style.top = `${Math.max(4, Math.min(y, innerHeight - height - 4))}px`
  }, [x, y])

  function move(event: KeyboardEvent) {
    const items = [...(box.current?.querySelectorAll<HTMLElement>('[role^=menuitem]:not(:disabled)') ?? [])]
    const at = items.indexOf(document.activeElement as HTMLElement)
    const go = (index: number) => items[(index + items.length) % items.length]?.focus()
    if (event.key === 'ArrowDown') go(at + 1)
    else if (event.key === 'ArrowUp') go(at < 0 ? -1 : at - 1)
    else if (event.key === 'Home') go(0)
    else if (event.key === 'End') go(-1)
    else if (event.key === 'Escape' || event.key === 'Tab') close()
    else if (event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.metaKey) {
      // Letters in quick succession are the beginning of a name. The same one again goes to the next name with it.
      const letter = event.key.toLowerCase()
      const text = event.timeStamp - typed.current.at < PAUSE ? typed.current.text + letter : letter
      typed.current = { text, at: event.timeStamp }
      const start = [...text].every((each) => each === letter) ? letter : text
      const first = start === letter ? at + 1 : Math.max(at, 0)
      const inOrder = [...items.slice(first), ...items.slice(0, first)]
      inOrder.find((item) => item.textContent?.trim().toLowerCase().startsWith(start))?.focus()
    } else return
    event.preventDefault()
    event.stopPropagation()
  }

  return (
    <div
      ref={box}
      role="menu"
      aria-label={label}
      tabIndex={-1}
      onKeyDown={move}
      onContextMenu={(event) => event.preventDefault()}
      className="fixed z-40 max-h-[90vh] min-w-52 overflow-y-auto rounded-lg border border-line bg-panel p-1 shadow-pop outline-none"
    >
      {entries.map((entry, index) => {
        const key = `${index}`
        if (entry === 'line') return <hr key={key} className="my-1 border-line" />
        if ('show' in entry) return <div key={key}>{entry.show(close)}</div>
        const { label: name, icon: Icon, keys, checked, danger, disabled, pick, more } = entry
        return (
          <button
            key={key}
            type="button"
            {...(checked === undefined ? { role: 'menuitem' } : { role: 'menuitemcheckbox', 'aria-checked': checked })}
            disabled={disabled}
            onPointerEnter={(event) => event.currentTarget.focus({ preventScroll: true })}
            onClick={() => {
              const place = box.current?.getBoundingClientRect() ?? { x, y }
              close()
              if (more) openMenu({ x: place.x, y: place.y }, more(), name)
              pick?.()
            }}
            className={`flex h-7 w-full items-center gap-2 rounded-md px-2 text-left outline-none focus:bg-hover disabled:opacity-40 ${danger ? 'text-bad' : ''}`}
          >
            <span className="w-4">
              {checked ? <Check size={14} aria-hidden="true" /> : Icon && <Icon size={14} aria-hidden="true" />}
            </span>
            <span className="flex-1">{name}</span>
            {keys && keys.length > (singleKeys ? 0 : 1) && <span className="pl-4 text-faint text-xs"> {keys}</span>}
          </button>
        )
      })}
    </div>
  )
}
