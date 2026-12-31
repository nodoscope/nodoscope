import type { Pyramid } from '../api/contracts.gen'

// Nobody can record every brightness. So the page works out these tiles itself, from the recorded one. What was all black or
// all white there stays so, which is good enough to look at. Nothing is measured in these pictures.

export type Look = { low: number; high: number; channel?: number }

/** The new shade of each of the 256 old ones. The same as shown() in core_nodes/_look.py, there and back. */
export function shades({ channels = [], colour }: Pyramid, look: Look, gamma: number): Uint8ClampedArray<ArrayBuffer> {
  const { low: black = 0, high: white = 255 } = channels[look.channel ?? 0] ?? {}
  const isPhoto = colour && black === 0 && white === 255 // its numbers are shown as they are
  const found = new Uint8ClampedArray(256)
  for (const shade of found.keys()) {
    const share = isPhoto ? shade / 255 : Math.min(1, (shade + 0.5) / 255) ** (1 / gamma) // each stands for a small range
    const value = black + share * (white - black)
    const now = Math.min(1, Math.max(0, (value - look.low) / Math.max(look.high - look.low, 1e-9)))
    found[shade] = Math.floor(now ** gamma * 255)
  }
  return found
}

export async function tileWith(tile: Blob, about: Pyramid, look: Look, gamma: number): Promise<Blob> {
  const picture = await createImageBitmap(tile)
  const canvas = new OffscreenCanvas(picture.width, picture.height)
  const pen = canvas.getContext('2d')
  if (!pen) return tile
  pen.drawImage(picture, 0, 0)
  const pixels = pen.getImageData(0, 0, canvas.width, canvas.height)
  const now = shades(about, look, gamma)
  for (let at = 0; at < pixels.data.length; at += 4) {
    const old = pixels.data.slice(at, at + 3)
    for (const side of old.keys()) pixels.data[at + side] = now[old[look.channel ?? side] ?? 0] ?? 0
  }
  pen.putImageData(pixels, 0, 0)
  return canvas.convertToBlob()
}
