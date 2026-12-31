import { type ReactNode, type RefObject, useLayoutEffect, useRef, useState } from 'react'
import { t } from '../i18n'
import { useScreen } from '../store/screen'
import { Splitter } from '../ui/Splitter'

const WIDE = 900 // pixels

/** In a wide viewer the table goes beside the picture. Below it, both would be low, and most of the space empty. */
function useBeside(box: RefObject<HTMLElement | null>): boolean {
  const [beside, setBeside] = useState(false)
  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    const look = () => setBeside(element.clientWidth >= Math.max(WIDE, 1.3 * element.clientHeight))
    look()
    const watcher = new ResizeObserver(look)
    watcher.observe(element)
    return () => watcher.disconnect()
  }, [box])
  return beside
}

/** The picture, and what belongs to it: a table or a list. The user can move the edge between them. */
export function Split({ picture, children }: { picture: ReactNode; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  const beside = useBeside(box)
  const share = useScreen((screen) => (beside ? screen.viewerSide : screen.viewerShare))
  const valueAt = ({ x, y }: { x: number; y: number }) => {
    const { left = 0, top = 0, width = 1, height = 1 } = box.current?.getBoundingClientRect() ?? {}
    return beside ? (x - left) / width : (y - top) / height
  }
  return (
    <div ref={box} className={`flex min-h-0 flex-1 ${beside ? '' : 'flex-col'}`}>
      <div className="flex min-h-0 min-w-0 flex-col" style={{ flex: `${share} 1 0` }}>
        {picture}
      </div>
      <Splitter
        label={t(beside ? 'viewer.split.beside' : 'viewer.split')}
        upright={beside}
        value={share}
        least={0.2}
        most={0.9}
        step={0.05}
        valueAt={valueAt}
        onChange={(value) => useScreen.setState(beside ? { viewerSide: value } : { viewerShare: value })}
      />
      <div className="flex min-h-0 min-w-0 flex-col" style={{ flex: `${1 - share} 1 0` }}>
        {children}
      </div>
    </div>
  )
}
