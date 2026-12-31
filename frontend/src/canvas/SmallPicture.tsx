import { useEffect, useRef } from 'react'
import { previewOf } from '../api/artifacts'
import type { ResultItem, Rows } from '../api/contracts.gen'
import { imageBelow, sizeOf } from '../graph/shown'
import { useFlow } from '../store/flow'
import { useStatus } from '../store/status'
import { useAnswer } from '../ui/answer'
import type { Size } from '../viewer/place'
import { objectsOn } from './small'

type Props = {
  node: string
  item: ResultItem
  /** The longer side of the picture */
  pixels: number
  /** false: the image alone */
  overlay?: boolean
}

/** An image, labels on their image, or outlines on their image. Drawn without the graphics chip. */
export function SmallPicture({ node, item, pixels, overlay = true }: Props) {
  const size = sizeOf(item)
  const below = useBelow(node, item)
  const own = overlay || !below
  return (
    <div className="relative size-full">
      {below && <Picture id={below} pixels={pixels} />}
      {own && !item.rows && <Picture id={item.id} pixels={pixels} />}
      {own && item.rows && size && <Objects id={item.id} rows={item.rows} size={size} pixels={pixels} />}
    </div>
  )
}

const Picture = ({ id, pixels }: { id: string; pixels: number }) => (
  <img
    src={previewOf(id, pixels)}
    alt=""
    draggable={false}
    decoding="async"
    className="absolute inset-0 size-full object-contain"
  />
)

/** The id of the image under labels or outlines. */
function useBelow(node: string, item: ResultItem): string | null {
  const graph = useFlow((flow) => flow.graph)
  return useStatus((status) => {
    const size = sizeOf(item)
    return size && item.type !== 'Image' && item.type !== 'File'
      ? (imageBelow(graph, status.shown, node, size)?.item.id ?? null)
      : null
  })
}

type ObjectsProps = { id: string; rows: Rows; size: Size; pixels: number }

function Objects({ id, rows, size: { width, height }, pixels }: ObjectsProps) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const scale = Math.min(1, pixels / Math.max(width, height))
  // If it doesn't work, the caption still says how many there are.
  const { value: draw } = useAnswer(id, () => objectsOn(id, rows, { width, height }, scale))
  useEffect(() => {
    const context = canvas.current?.getContext('2d')
    if (!context || !draw) return
    context.clearRect(0, 0, context.canvas.width, context.canvas.height)
    draw(context)
  }, [draw])
  return (
    <canvas
      ref={canvas}
      width={Math.max(1, Math.round(width * scale))}
      height={Math.max(1, Math.round(height * scale))}
      className="absolute inset-0 size-full object-contain"
    />
  )
}
