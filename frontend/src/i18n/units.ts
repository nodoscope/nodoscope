import type { Column, JsonValue, PixelSize, Raster, ResultItem } from '../api/contracts.gen'
import { count, show, t } from '.'

// Columns, units and values as people write them. A column name can only use plain letters, so "area_um2" is shown as
// "Area" in "µm²". The same units are in nodoscope_sdk/units.py.

const LENGTHS: Record<string, number> = { nm: 1e-9, um: 1e-6, mm: 1e-3, cm: 1e-2, m: 1 }
const WRITTEN: Record<string, string> = { um: 'µm', pct: '%', deg: '°' }
const NAMES: Record<string, string> = { rmse: 'RMSE', r2: 'R²' }

/** The units for lengths, from small to large, and how many metres each of them has. */
export const lengths = (): [string, number][] => Object.entries(LENGTHS)

/** "um2" becomes "µm²", and "per_mm2" becomes "per mm²". */
export function unitText(unit: string): string {
  if (unit.startsWith('per_')) return t('unit.per', { unit: unitText(unit.slice(4)) })
  const base = unit.replace(/2$/, '')
  const area = base !== unit && base in LENGTHS
  return area ? `${WRITTEN[base] ?? base}²` : (WRITTEN[unit] ?? unit)
}

/** The name without its unit. */
export function nameOf({ name, unit, label }: Column): string {
  const ending = `_${unit}`
  const text = label || (unit && name.endsWith(ending) ? name.slice(0, -ending.length) : name)
  const words = text.replaceAll('_', ' ').trim()
  return NAMES[words] ?? (words.length < 2 ? words : words.charAt(0).toUpperCase() + words.slice(1))
}

/** "Area (µm²)" */
export const nameWithUnit = (column: Column): string =>
  column.unit ? t('unit.after', { name: nameOf(column), unit: unitText(column.unit) }) : nameOf(column)

export function valueText(value: JsonValue): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'boolean') return t(value ? 'yes' : 'no')
  return typeof value === 'number' ? show(value) : String(value)
}

export function valueWithUnit(value: JsonValue, { unit }: Column): string {
  const text = valueText(value)
  if (!unit || !text) return text
  const written = unitText(unit)
  return written === '°' ? `${text}°` : t('length', { n: text, unit: written })
}

/** "62 %", "4.1 %" or "< 0.1 %" */
export function shareText(share: number): string {
  const n = Number((100 * share).toFixed(share < 0.1 ? 1 : 0))
  return t('length', { n: share > 0 && !n ? t('less', { n: 0.1 }) : n, unit: '%' })
}

/** "0.65 µm", or both sides if a pixel isn't square. In a smaller unit if the number is hard to read, such as 0.016 m.
 *  The sides of a pixel of a stitched map often differ by a few micrometres, which only looks like a mistake. */
export function pixelText({ x, y, unit }: PixelSize): string {
  const units = lengths()
  const inUnit = (at: number) => Math.max(x, y) / (units[at]?.[1] ?? 1)
  let at = units.findIndex(([name]) => name === unit)
  if (inUnit(at) < 0.1) while (at > 0 && inUnit(at) < 1) at -= 1
  const [name, size] = units[at] ?? ['m', 1]
  const square = Math.abs(x - y) < 0.001 * Math.max(x, y)
  const n = square ? show((x + y) / 2 / size) : `${show(x / size)} × ${show(y / size)}`
  return t('length', { n, unit: unitText(name) })
}

/** "156 objects" or "5 rows". Of labels too, if the node that made them knows it. Images have nothing to count. */
export function countOf({ type, rows, raster }: Pick<ResultItem, 'type' | 'rows' | 'raster'>): string | null {
  const n = rows?.count ?? raster?.objects ?? null
  if (n === null) return null
  return count(type === 'Table' ? 'count.rows' : type === 'Regions' ? 'count.regions' : 'count.objects', n)
}

type Size = Pick<Raster, 'width' | 'height' | 'dtype' | 'bands' | 'pixel_size'>

/** "520 × 696 px · 16 bit · 0.65 µm per pixel". The pixels of labels are only numbers, so their depth says nothing. */
export function rasterText({ width, height, dtype, bands, pixel_size: pixel }: Size, pixels: boolean): string {
  const bits = Number(dtype.match(/\d+$/)?.[0] ?? 0)
  return [
    t('size.pixels', { width, height }),
    pixels && bits > 0 && t(dtype.startsWith('float') ? 'size.bits.float' : 'size.bits', { bits }),
    pixels && bands > 1 && t('size.channels', { n: bands }),
    pixel ? t('size.perPixel', { size: pixelText(pixel) }) : t('size.unknown'),
  ]
    .filter(Boolean)
    .join(' · ')
}
