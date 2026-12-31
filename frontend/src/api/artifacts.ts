import { address, ask, type Query, send } from './ask'
import type { JsonValue, Pyramid, RowsPage } from './contracts.gen'
import { decode } from './shapes'

// Pictures and tables. An id always means the same content, so the browser keeps the answers for good, and this page
// keeps the last ones ready for use. The version changes when Nodoscope answers differently. It arrives with the first
// message of the server, before anything is shown.

let version = ''

export function drawnWith(pictures: string) {
  version = pictures
}

const at = (what: string, id: string, query: Query = {}): string =>
  address(`/api/artifact/${what}`, { id, ...query, v: version })

export const previewOf = (id: string, size: number): string => at('preview', id, { size })

/** A web page that a node has made. */
export const pageOf = (id: string): string => at('page', id)

/** `hide`: the numbers of the classes in labels that aren't shown, such as "1,3". */
export type Look = { channel?: number; low?: number; high?: number; hide?: string }

/** Its colours are multiplied by their opacity already, so that they are right between two pixels too. */
export async function tileOf(id: string, level: number, x: number, y: number, look: Look, signal?: AbortSignal) {
  const answer = await send(at('tile', id, { level, x, y, ...look }), { signal })
  return createImageBitmap(await answer.blob(), { premultiplyAlpha: 'premultiply' })
}

/** Remembers the last answers. A question that failed is asked again. */
export function keeper<T>(most: number, load: (url: string) => Promise<T>): (url: string) => Promise<T> {
  const kept = new Map<string, Promise<T>>()
  return (url) => {
    const old = kept.get(url)
    const found = old ?? load(url)
    kept.delete(url)
    kept.set(url, found)
    if (!old) found.catch(() => kept.delete(url))
    const oldest = kept.keys().next().value
    if (kept.size > most && oldest !== undefined) kept.delete(oldest)
    return found
  }
}

const bytes = async (url: string) => (await send(url)).arrayBuffer()

const outlines = keeper(60, async (url) => decode(await bytes(url)))
const points = keeper(8, async (url) => new Float32Array(await bytes(url)))
const abouts = keeper(60, (url) => ask<Pyramid>(url))
const columns = keeper(12, async (url) => (await ask<{ values: JsonValue[] }>(url)).values)
const pages = keeper(120, (url) => ask<RowsPage>(url))

/** Outlines that touch the box "left,top,right,bottom", or the first ones of all. */
export const outlinesOf = (id: string, query: { box?: string; limit?: number } = {}) =>
  outlines(at('shapes', id, query))
/** x and y of every object, in pixels. */
export const pointsOf = (id: string) => points(at('points', id))
/** Size and channels of an image, and how bright they are. */
export const aboutImage = (id: string) => abouts(at('describe', id))
/** All values of a column, in the order of the rows. */
export const valuesOf = (id: string, name: string) => columns(at('column', id, { name }))

export type Page = { offset?: number; limit: number; sort?: string; down?: boolean; around?: number }

export const rowsOf = (id: string, page: Page) => pages(at('rows', id, page))
