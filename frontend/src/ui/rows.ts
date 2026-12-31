import { useCallback, useLayoutEffect, useRef, useState } from 'react'

const MORE = 8 // rows above and below those in sight

/**
 * For long lists: only the rows in sight are drawn. `height` is that of one row, and `head` is what stays at the top.
 */
export function useRows(total: number, height: number, head = 0) {
  const box = useRef<HTMLDivElement>(null)
  const [sight, setSight] = useState({ top: 0, height: 0 })

  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    const look = () => setSight({ top: element.scrollTop, height: element.clientHeight })
    look()
    const watcher = new ResizeObserver(look)
    watcher.observe(element)
    element.addEventListener('scroll', look, { passive: true })
    return () => {
      watcher.disconnect()
      element.removeEventListener('scroll', look)
    }
  }, [])

  /** Moves the list only if the row can't be seen. */
  const reveal = useCallback(
    (row: number, middle = false) => {
      const element = box.current
      if (!element) return
      const [top, room] = [row * height, element.clientHeight - head]
      const above = top < element.scrollTop
      if (!above && top + height <= element.scrollTop + room) return
      if (middle) element.scrollTop = top - (room - height) / 2
      else element.scrollTop = above ? top : top + height - room
    },
    [height, head],
  )

  const first = Math.min(Math.max(0, Math.floor(sight.top / height) - MORE), Math.max(0, total - 1))
  const end = Math.min(total, Math.ceil((sight.top + sight.height) / height) + MORE)
  return { box, first, end, reveal, inSight: Math.max(1, Math.floor((sight.height - head) / height)) }
}
