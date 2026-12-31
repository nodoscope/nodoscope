import type { Area, PixelSize, Sheet } from '../api/contracts.gen'
import type { Corner } from './plots'

// The value of a setting that the user draws: areas or points, on sheets. documentation/spec/nodes.md says what a sheet holds.
// Every function returns a new list and leaves the old one as it is.

/** The image that the user draws on. */
export type Base = {
  /** Its name */
  key: string
  width: number
  height: number
  pixel: PixelSize | null
  /** For a map: its projection, and how to get from pixels to the ground */
  ground: { crs: string; transform: number[] } | null
  /** There are other images as well */
  several: boolean
  /** Of all images. null: they aren't known yet */
  names: string[] | null
}

/** How large a pixel is in the unit of the gaps between plots: metres on a map, and pixels on a photo. */
export const inGaps = ({ ground, pixel }: Base): Corner => (ground && pixel ? [pixel.x, pixel.y] : [1, 1])

/** Where an area is in the setting. */
export type Place = { sheet: number; area: number }

/** A sheet for this image whose places can't be found on it. */
export type Lost = {
  sheet: number
  why: 'size' | 'map' | 'photo' | 'projection'
  areas: number
  points: number
  size: [number, number] | null
}

export const isFor = (sheet: Sheet, key: string): boolean => (sheet.item ?? key) === key

function whyLost({ crs, size }: Sheet, { ground, width, height }: Base): Lost['why'] | null {
  if (crs) return ground ? (ground.crs === crs ? null : 'projection') : 'map'
  if (size?.[0] === width && size[1] === height) return null
  return ground ? 'photo' : 'size'
}

/** From the places of a sheet to pixels of the image. */
function toImage(sheet: Sheet, { ground }: Base): (place: Corner) => Corner {
  if (!sheet.crs || !ground) return (place) => place
  const [a = 1, b = 0, c = 0, d = 0, e = 1, f = 0] = ground.transform
  const size = a * e - b * d
  return ([x, y]) => [(e * (x - c) - b * (y - f)) / size, (a * (y - f) - d * (x - c)) / size]
}

/** From pixels to the places of a new sheet. As exact as anybody can click: a twentieth of a pixel. */
function toSheet({ ground }: Base): (at: Corner) => Corner {
  const [a = 1, b = 0, c = 0, d = 0, e = 1, f = 0] = ground?.transform ?? []
  const digits = Math.min(12, Math.max(0, Math.ceil(-Math.log10(Math.hypot(a, d) / 20))))
  const round = (value: number) => Number(value.toFixed(digits))
  return ([x, y]) => [round(a * x + b * y + c), round(d * x + e * y + f)]
}

const changed = <T>(list: T[], at: number, change: (old: T) => T): T[] =>
  list.map((each, index) => (index === at ? change(each) : each))

/** The sheet for new things, which may have to be made. `item` null: for every image. */
function sheetFor(sheets: Sheet[], base: Base, item: string | null): [Sheet[], number] {
  const at = sheets.findIndex((sheet) => (sheet.item ?? null) === item && !whyLost(sheet, base))
  if (at >= 0) return [sheets, at]
  const kind: Sheet = base.ground ? { crs: base.ground.crs } : { size: [base.width, base.height] }
  return [[...sheets, { ...(item !== null && { item }), ...kind }], sheets.length]
}

// --- areas ---

/** An area as it is on the image. */
export type Drawn = {
  place: Place
  /** With corners in pixels */
  area: Area
  /** Its number in the list, which is its name if it has no other one */
  number: number
  /** On every image, and not only on this one */
  everywhere: boolean
}

/** What was drawn for this image. Areas that can't be shown on it have a number too, as in the results. */
export function areasOn(sheets: Sheet[], base: Base): { drawn: Drawn[]; lost: Lost[] } {
  const [drawn, lost]: [Drawn[], Lost[]] = [[], []]
  let number = 1
  sheets.forEach((sheet, at) => {
    const { areas = [], points = [], item } = sheet
    if (!isFor(sheet, base.key)) return
    const why = whyLost(sheet, base)
    if (why) lost.push({ sheet: at, why, areas: areas.length, points: points.length, size: sheet.size ?? null })
    const move = toImage(sheet, base)
    areas.forEach((area, index) => {
      const place = { sheet: at, area: index }
      const here = { ...area, corners: area.corners.map(move) }
      if (!why) drawn.push({ place, area: here, number, everywhere: item === undefined || item === null })
      number += 1
    })
  })
  return { drawn, lost }
}

/** Without a sheet that has become empty. */
const filled = (sheets: Sheet[]): Sheet[] => sheets.filter(({ areas, points }) => areas?.length || points)

/** `area` has its corners in pixels. */
export function withArea(sheets: Sheet[], base: Base, area: Area, everywhere: boolean): [Sheet[], Place] {
  // A map of the next flight has another name. And who has one photo now may have another one later.
  const item = everywhere || base.ground || !base.several ? null : base.key
  const [all, at] = sheetFor(sheets, base, item)
  const place = { sheet: at, area: all[at]?.areas?.length ?? 0 }
  const placed = { ...area, corners: area.corners.map(toSheet(base)) }
  return [changed(all, at, (sheet) => ({ ...sheet, areas: [...(sheet.areas ?? []), placed] })), place]
}

/** Changes everything about an area but its corners. */
export const changeArea = (sheets: Sheet[], { sheet, area }: Place, change: (old: Area) => Area): Sheet[] =>
  changed(sheets, sheet, (old) => ({ ...old, areas: changed(old.areas ?? [], area, change) }))

/** `corners` are in pixels. Only those that have moved are written again, so the others stay exactly where they are. */
export function moveCorners(sheets: Sheet[], base: Base, place: Place, corners: Corner[]): Sheet[] {
  const sheet = sheets[place.sheet]
  if (!sheet) return sheets
  const [write, read] = [toSheet(base), toImage(sheet, base)]
  return changeArea(sheets, place, (old) => {
    const known = old.corners.map((corner) => ({ corner, at: read(corner) }))
    const same = ([x, y]: Corner) => known.find(({ at }) => Math.hypot(at[0] - x, at[1] - y) < 1e-6)?.corner
    return { ...old, corners: corners.map((corner) => same(corner) ?? write(corner)) }
  })
}

export const withoutArea = (sheets: Sheet[], { sheet, area }: Place): Sheet[] =>
  filled(changed(sheets, sheet, (old) => ({ ...old, areas: (old.areas ?? []).filter((_, index) => index !== area) })))

/** From this image to every image, or the other way. */
export function spread(sheets: Sheet[], base: Base, place: Place, everywhere: boolean): [Sheet[], Place] {
  const area = sheets[place.sheet]?.areas?.[place.area]
  if (!area) return [sheets, place]
  const [all, at] = sheetFor(sheets, base, everywhere ? null : base.key)
  const last = all[at]?.areas?.length ?? 0
  const more = changed(all, at, (sheet) => ({ ...sheet, areas: [...(sheet.areas ?? []), area] }))
  const found = withoutArea(more, place)
  // Its old sheet is gone if nothing else was on it.
  return [found, { sheet: found.length < more.length && place.sheet < at ? at - 1 : at, area: last }]
}

// --- sheets that can't be shown ---

export const withoutSheets = (sheets: Sheet[], at: number[]): Sheet[] =>
  sheets.filter((_, index) => !at.includes(index))

/** What was drawn on images that aren't there any more, for example because the files have other names now. */
export type Left = {
  sheets: number[]
  images: string[]
  areas: number
  points: number
  /** They are from one image, and they have a place on this one as well */
  fits: boolean
}

export function leftOver(sheets: Sheet[], base: Base): Left | null {
  if (!base.names) return null
  const names = new Set(base.names)
  const found = [...sheets.entries()].filter(([, { item }]) => item && !names.has(item))
  if (!found.length) return null
  const images = [...new Set(found.map(([, { item }]) => item ?? ''))]
  const sum = (key: 'areas' | 'points') => found.reduce((all, [, sheet]) => all + (sheet[key]?.length ?? 0), 0)
  const fits = images.length === 1 && found.every(([, sheet]) => [null, 'projection'].includes(whyLost(sheet, base)))
  return { sheets: found.map(([at]) => at), images, areas: sum('areas'), points: sum('points'), fits }
}

/** It is the same image as before, but it has another name now. */
export const renamed = (sheets: Sheet[], at: number[], { key }: Base): Sheet[] =>
  sheets.map((sheet, index) => (at.includes(index) ? { ...sheet, item: key } : sheet))

/** On how many images somebody has drawn or counted. */
export function imagesWith(sheets: Sheet[], { names }: Base): number {
  const items = new Set(sheets.map(({ item }) => item ?? null)) // null: on every image
  return names?.filter((name) => items.has(null) || items.has(name)).length ?? 0
}

// --- points ---

export type Counted = {
  /** null: nobody has counted on this image */
  points: Corner[] | null
  /** Regions in which the user has looked and found nothing */
  none: string[]
  lost: Lost[]
}

export function pointsOn(sheets: Sheet[], base: Base): Counted {
  const { lost } = areasOn(sheets, base)
  const mine = sheets.filter((sheet) => isFor(sheet, base.key) && !whyLost(sheet, base))
  return {
    points: mine.length ? mine.flatMap((sheet) => (sheet.points ?? []).map(toImage(sheet, base))) : null,
    none: mine.flatMap(({ none = [] }) => none),
    lost,
  }
}

/** A count is always about one image, because another one shows other things at the same place. */
export function withPoint(sheets: Sheet[], base: Base, at: Corner, regions: string[] = []): Sheet[] {
  const [all, own] = sheetFor(sheets, base, base.key)
  // There is something in these regions after all.
  return changed(all, own, (sheet) => ({
    ...sheet,
    points: [...(sheet.points ?? []), toSheet(base)(at)],
    ...(sheet.none && { none: sheet.none.filter((name) => !regions.includes(name)) }),
  }))
}

/** `at`: its number among all points of this image. */
export function withoutPoint(sheets: Sheet[], base: Base, at: number): Sheet[] {
  let before = 0
  return sheets.map((sheet) => {
    if (!isFor(sheet, base.key) || whyLost(sheet, base)) return sheet
    const [points, first] = [sheet.points ?? [], before]
    before += points.length
    if (at < first || at >= before) return sheet
    return { ...sheet, points: points.filter((_, index) => first + index !== at) }
  })
}

/** The user has looked: there is nothing on this image, or in this region. Or the other way: nobody has looked. */
export function nothingIn(sheets: Sheet[], base: Base, region: string | null, looked: boolean): Sheet[] {
  if (!looked && region !== null) {
    return sheets.map((sheet) =>
      isFor(sheet, base.key) ? { ...sheet, none: sheet.none?.filter((name) => name !== region) } : sheet,
    )
  }
  if (!looked) return sheets.filter((sheet) => !isFor(sheet, base.key))
  const [all, own] = sheetFor(sheets, base, base.key)
  return changed(all, own, (sheet) => ({
    ...sheet,
    points: sheet.points ?? [],
    ...(region !== null && { none: [...(sheet.none ?? []).filter((name) => name !== region), region] }),
  }))
}
