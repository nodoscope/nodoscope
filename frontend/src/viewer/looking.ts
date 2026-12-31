import { create } from 'zustand'
import { between, fitted, kept, type Size, type Spot, type View, viewOf, viewOfPart, zoomed } from './place'

// Which part of the image is in sight. The picture, its buttons, the table and the shortcuts all come here.

type Looking = {
  image: Size | null
  frame: Size
  view: View | null
  /** Where a movement ends. What is needed there is loaded before the picture arrives */
  goal: View | null
  /** The user has moved the picture. Until then the whole image is shown, also when the window changes */
  free: boolean
}

export const useLooking = create<Looking>()(() => ({
  image: null,
  frame: { width: 0, height: 0 },
  view: null,
  goal: null,
  free: false,
}))

const { getState: get, setState: set } = useLooking

const GLIDE = 220 // milliseconds
let next = 0

const still = (view: View | null) => ({ view, goal: view })

export function setFrame(frame: Size) {
  if (!frame.width || !frame.height) return
  const { image, view, free } = get()
  set({ frame, ...still(image && (view && free ? kept(view, image, frame) : fitted(image, frame))) })
}

/** The next image of the same size is shown at the same place, so that the two can be compared. */
export function setImage({ width, height }: Size) {
  const { image, frame } = get()
  if (image?.width === width && image.height === height) return
  cancelAnimationFrame(next)
  const now = { width, height }
  set({ image: now, ...still(frame.width ? fitted(now, frame) : null), free: false })
}

export function lookAt(view: View, free = true) {
  cancelAnimationFrame(next)
  const { image, frame } = get()
  if (image) set({ ...still(kept(view, image, frame)), free })
}

export function glide(to: View, free = true) {
  const { image, frame, view: from } = get()
  if (!image) return
  const end = kept(to, image, frame)
  if (!from || matchMedia('(prefers-reduced-motion: reduce)').matches) {
    lookAt(end, free)
    return
  }
  cancelAnimationFrame(next)
  set({ goal: end, free })
  const begin = performance.now()
  const move = (now: number) => {
    const share = Math.min(1, Math.max(0, now - begin) / GLIDE)
    if (share === 1) {
      set(still(end))
      return
    }
    set({ view: between(from, end, 1 - (1 - share) ** 3) }) // fast at first, then slower
    next = requestAnimationFrame(move)
  }
  next = requestAnimationFrame(move)
}

export function showAll() {
  const { image, frame } = get()
  if (image) glide(fitted(image, frame), false)
}

/** 1 doubles the size. */
export function zoomBy(steps: number) {
  const { view, frame } = get()
  if (view) glide(zoomed(view, frame, Math.round(view.zoom + steps)))
}

/** One pixel of the image is one pixel on the screen. */
export function wholePixels() {
  const { view, frame } = get()
  if (view) glide(zoomed(view, frame, 0))
}

/** Goes to a part of the image, such as a plot. */
export function showPart(left: number, top: number, right: number, bottom: number) {
  const { image, frame } = get()
  if (image && frame.width) glide(viewOfPart(left, top, right, bottom, frame))
}

/** Moves only as far as needed. `size` is the longer side of the object in pixels of the image. */
export function bringIntoSight(at: Spot, size: number) {
  const { image, view, frame } = get()
  if (!image || !view || !frame.width) return
  const to = viewOf(at, size, view, image, frame)
  if (to.x !== view.x || to.y !== view.y || to.zoom !== view.zoom) glide(to)
}
