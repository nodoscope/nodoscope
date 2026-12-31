import type { Area, Plots } from '../api/contracts.gen'

// The plots of areas that the user drew. The nodes compute the same ones in core_nodes/_drawn.py, and
// tests/shared/plots.json makes sure of it.

/** x and y, in pixels of the image */
export type Corner = [number, number]

/** An area, or a part of one that is divided. */
export type Plot = { name: string; corners: Corner[] }

/**
 * An area, or the plots in its place if it is divided. `pixel` is the size of a pixel in the unit of the gaps, and
 * `number` that of the area, which is its name if it has no other one.
 */
export const plotsOf = (area: Area, pixel: Corner, number: number): Plot[] =>
  divided(area, pixel) ?? [{ name: area.name?.trim() || String(number), corners: area.corners }]

/** null: it isn't divided, or the gaps leave no room for the plots. */
export function divided({ name = '', corners, plots }: Area, pixel: Corner): Plot[] | null {
  const [one, two, three, four] = corners
  if (!plots || !one || !two || !three || !four) return null
  const { rows = 1, columns = 1, back = false } = plots
  const length = (from: Corner, to: Corner) => Math.hypot((to[0] - from[0]) * pixel[0], (to[1] - from[1]) * pixel[1])
  const across = shares(columns, plots.between_columns ?? 0, (length(one, two) + length(four, three)) / 2)
  const down = shares(rows, plots.between_rows ?? 0, (length(one, four) + length(two, three)) / 2)
  if (!across || !down) return null
  const place = (right: number, low: number): Corner => {
    const along = (axis: 0 | 1) =>
      (1 - low) * ((1 - right) * one[axis] + right * two[axis]) + low * ((1 - right) * four[axis] + right * three[axis])
    return [along(0), along(1)]
  }
  return down.flatMap(([top, bottom], row) =>
    across.map(([left, right], column) => {
      const at = back && row % 2 ? columns - 1 - column : column
      return {
        name: `${name.trim()} ${nameOf(plots, row, at)}`.trim(),
        corners: [place(left, top), place(right, top), place(right, bottom), place(left, bottom)],
      }
    }),
  )
}

function nameOf({ names = 'A1', columns = 1 }: Plots, row: number, column: number): string {
  if (names === '1') return String(row * columns + column + 1)
  if (names === '101') return String((row + 1) * (columns < 100 ? 100 : 1000) + column + 1)
  return `${letters(row)}${column + 1}`
}

/** Where each row or column begins and ends, as shares of the side that it divides. */
function shares(count: number, gap: number, side: number): Corner[] | null {
  const between = side ? gap / side : 0
  const each = (1 - (count - 1) * between) / count
  if (each <= 0) return null
  return Array.from({ length: count }, (_, at) => [at * (each + between), at * (each + between) + each])
}

/** A to Z, then AA, AB and so on. */
function letters(row: number): string {
  let text = ''
  for (let rest = row + 1; rest > 0; rest = Math.floor((rest - 1) / 26)) {
    text = String.fromCharCode(65 + ((rest - 1) % 26)) + text
  }
  return text
}

/** The second "plot 3" becomes "plot 3 (2)", as in the results. */
export function allDifferent(names: string[]): string[] {
  const [taken, seen] = [new Set(names), new Map<string, number>()]
  return names.map((name) => {
    const times = (seen.get(name) ?? 0) + 1
    seen.set(name, times)
    let [free, number] = [name, times]
    while (times > 1 && taken.has(free)) {
      free = `${name} (${number})`
      number += 1
    }
    taken.add(free)
    return free
  })
}
