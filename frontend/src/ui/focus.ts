// For people who use the keyboard. F6 goes from one part of the page to the next, as in many programs. The parts are the
// elements with `data-part`, in the order of the page.

const CAN_HAVE_IT = ['button', 'a[href]', 'input', 'select', 'textarea', '[tabindex="0"]']
  .map((kind) => `${kind}:not(:disabled)`)
  .join()

const before = new WeakMap<Element, HTMLElement>()
let byKey = false

/** Was a key the last thing that the user pressed, and not a button of the mouse? */
export const usesKeys = () => byKey

export function watchFocus() {
  const pressed = (key: boolean) => () => {
    byKey = key
  }
  window.addEventListener('keydown', pressed(true), true)
  window.addEventListener('pointerdown', pressed(false), true)
  document.addEventListener('focusin', ({ target }) => {
    const part = target instanceof HTMLElement ? target.closest('[data-part]') : null
    if (part && part !== target) before.set(part, target as HTMLElement)
  })
}

/**
 * Goes to the next part of the page, or to the previous one, and there to what had the focus the last time.
 * `entrance` finds the place to begin in the canvas.
 */
export function goToPart(step: 1 | -1, entrance: () => HTMLElement | null) {
  for (const open of document.querySelectorAll<HTMLElement>(':popover-open')) open.hidePopover()
  const parts = [...document.querySelectorAll<HTMLElement>('[data-part]')].filter((part) => !part.closest('[inert]'))
  const at = parts.findIndex((part) => part.contains(document.activeElement))
  const canvas = parts.findIndex((part) => part.dataset.part === 'canvas')
  const next = parts[at < 0 ? canvas : (at + step + parts.length) % parts.length]
  if (!next) return
  const old = before.get(next)
  const first = () => (next.dataset.part === 'canvas' ? entrance() : next.querySelector<HTMLElement>(CAN_HAVE_IT))
  const target = old?.isConnected && old.checkVisibility() ? old : first()
  ;(target ?? next).focus({ preventScroll: true })
}
