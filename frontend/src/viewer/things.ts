import type { Layer } from '@deck.gl/core'
import { useMemo } from 'react'
import type { Column } from '../api/contracts.gen'
import { type Detail, detailOf, type Found, partOf, squareOf, useFound } from './found'
import { crowdLayer, DOT, fillLayer, lineFor, outlineLayers, pointLayer } from './layers'
import { type Size, scaleOf, type View } from './place'
import { type Density, densityOf, only, type Skip, usualSize } from './shapes'

// What lies on an image: objects, or regions together with what was counted in them.

export type Things = {
  id: string
  count: number
  column: Column | null
  /** They have the names of regions, which are needed */
  named: boolean
}

export type Loaded = {
  found: Found | null
  trouble: Error | null
  detail: Detail
  /** Width of the squares if there are too many things for a dot each, or 0 */
  square: number
}

/** As much of them as this zoom needs. `goal` is where the picture moves to, so that it is ready there. */
export function useThings(
  things: Things | null,
  size: Size,
  frame: Size,
  view: View | null,
  goal: View | null,
): Loaded {
  const count = things?.count ?? 0
  const detail: Detail = view ? detailOf(count, size, frame, view) : 'outlines'
  const needed: Detail = goal ? detailOf(count, size, frame, goal) : 'outlines'
  const part = goal && count ? partOf(count, frame, goal) : ''
  const id = count ? (things?.id ?? null) : null
  const { value: found, trouble } = useFound(id, things?.column ?? null, needed, part, things?.named)
  return { found, trouble, detail, square: view && detail === 'crowd' ? squareOf(view) : 0 }
}

type Drawn = {
  /** The insides of regions. Everything else lies on them */
  insides: Layer[]
  layers: Layer[]
  density: Density | null
}

/** `name` tells the layers of two kinds of things apart. */
export function useLayers(name: string, things: Loaded, size: Size, view: View | null, skip?: Skip): Drawn {
  const { found, detail, square } = things
  // While a run works, or when the window moves on, the old outlines stay until the new ones are there.
  const shown = useMemo(() => {
    const outlines = found?.outlines && detail === 'outlines' ? found.outlines : null
    return outlines && skip ? only(outlines, (row) => !skip(row)) : outlines
  }, [found, detail, skip])
  const density = useMemo(
    () => (found && square > 0 ? densityOf(found.points, size, square, skip) : null),
    [found, size, square, skip],
  )
  const usual = useMemo(() => (found?.boxes ? usualSize(found.boxes) : 0), [found])
  const thickness = lineFor(view ? usual * scaleOf(view) : 0)
  const colours = found?.colours ?? null
  const insides = useMemo(
    () => (shown && found?.names && colours ? [fillLayer(shown, colours, name)] : []),
    [name, found, shown, colours],
  )
  const layers = useMemo(() => {
    const dots = found && !shown && detail !== 'crowd' ? found.points : null
    return [
      ...(density ? [crowdLayer(density, size, name)] : []),
      pointLayer(dots, colours, (row) => !skip?.(row), detail === 'outlines' ? DOT : undefined, name),
      ...outlineLayers(shown, colours, thickness, name),
    ]
  }, [name, found, shown, colours, detail, density, skip, size, thickness])
  return { insides, layers, density }
}
