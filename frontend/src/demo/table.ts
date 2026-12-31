import type { Column, JsonValue, RowsPage } from '../api/contracts.gen'
import { Unknown } from './standin'

/** The recording has whole tables. The page asks for parts of them, in any order. */
export type Table = { columns: Column[]; rows: JsonValue[][] }

export function columnOf({ columns, rows }: Table, name: string): JsonValue[] {
  const at = columns.findIndex((column) => column.name === name)
  if (at < 0) throw new Unknown()
  return rows.map((row) => row[at] ?? null)
}

/** The same as `rows` in view/tables.py: empty cells always come last, and `around` gives the page with this row. */
export function pageOf(table: Table, query: URLSearchParams): RowsPage {
  const [limit, sort, around] = [Number(query.get('limit') ?? 100), query.get('sort'), query.get('around')]
  let numbers = table.rows.map((_, number) => number)
  if (sort !== null) {
    const values = columnOf(table, sort)
    const down = query.get('down') === 'true' ? -1 : 1
    numbers = numbers.sort((a, b) => compare(values[a] ?? null, values[b] ?? null, down))
  }
  const place = around === null ? 0 : Math.max(0, numbers.indexOf(Number(around)))
  const offset = around === null ? Number(query.get('offset') ?? 0) : Math.floor(place / limit) * limit
  const shown = numbers.slice(offset, offset + limit)
  const rows = shown.map((number) => table.rows[number] ?? [])
  return { total: table.rows.length, offset, columns: table.columns, rows, numbers: shown }
}

function compare(a: JsonValue, b: JsonValue, down: 1 | -1): number {
  if (a === null || b === null) return Number(a === null) - Number(b === null)
  return a === b ? 0 : (a as string) < (b as string) ? -down : down // numbers stay numbers
}
