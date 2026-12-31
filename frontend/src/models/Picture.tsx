import { useEffect, useRef } from 'react'
import type { ModelTrial } from '../api/contracts.gen'
import type { Paint } from '../viewer/colours'
import { type Areas, type Pixels, painted } from './pixels'

/** What the network has seen. Whatever it says about that lies on top. */
export const Below = ({ picture }: Pick<ModelTrial, 'picture'>) => (
  <img src={picture} alt="" draggable={false} className="absolute inset-0 size-full object-fill" />
)

type Props = { pixels: Pixels; areas: Areas; colours: readonly Paint[] }

/** The class of each pixel. */
export function Painted({ pixels: { width, height }, areas: { places }, colours }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const picture = new ImageData(painted(places, width, colours), width, height)
    canvas.current?.getContext('2d')?.putImageData(picture, 0, 0)
  }, [places, colours, width, height])
  return (
    <canvas
      ref={canvas}
      width={width}
      height={height}
      className="absolute inset-0 size-full forced-color-adjust-none"
    />
  )
}
