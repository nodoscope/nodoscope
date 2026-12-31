import { ArrowDown, ArrowUp } from 'lucide-react'
import { type KeyboardEvent, useEffect, useLayoutEffect, useState } from 'react'
import { type Page, rowsOf } from '../api/artifacts'
import { explain } from '../api/ask'
import type { Column, JsonValue, RowsPage } from '../api/contracts.gen'
import { t } from '../i18n'
import { nameOf, unitText, valueText, valueWithUnit } from '../i18n/units'
import { useAnswer } from '../ui/answer'
import { useRows } from '../ui/rows'

export type Values = Record<string, JsonValue>

type Props = {
  id: string
  /** null: they are known when the first rows are there, as for an Excel file */
  columns: Column[] | null
  label: string
  /** Number of the row in the table, whatever the order is */
  chosen: number | null
  /** The row was chosen somewhere else, so the table goes there */
  follow: boolean
  onChoose: (row: number, values: Values) => void
}

const [ROW, HEAD] = [26, 30] // pixels
const PAGE = 200 // rows in one answer
const MOST = 600_000 // rows. A browser can't make an element with more. Sorting brings the others to the top

type Order = { sort?: string; down?: boolean }
type Loaded = { key: string; total: number; columns: Column[]; pages: Map<number, RowsPage> }

/** A table of any length. It asks only for the rows in sight. */
export function Grid({ id, columns: known, label, chosen, follow, onChoose }: Props) {
  const [order, setOrder] = useState<Order>({})
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [trouble, setTrouble] = useState('')
  // The next image may have other columns.
  const { sort, down } = (known ?? loaded?.columns)?.some(({ name }) => name === order.sort) ? order : {}
  const key = JSON.stringify([id, sort, down])
  const total = Math.min(MOST, loaded?.total ?? 0)
  const { box, first, end, reveal, inSight } = useRows(total, ROW, HEAD)
  const [from, to] = [Math.floor(first / PAGE), Math.floor(Math.max(0, end - 1) / PAGE)]

  const ask = (page: Omit<Page, 'limit'>) => rowsOf(id, { ...page, limit: PAGE, sort, down: down || undefined })

  // biome-ignore lint/correctness/useExhaustiveDependencies: the key stands for the table and its order
  useLayoutEffect(() => {
    if (box.current) box.current.scrollTop = 0
  }, [key])

  // biome-ignore lint/correctness/useExhaustiveDependencies: the key stands for the table and its order
  useEffect(() => {
    let outdated = false
    const wanted = Array.from({ length: to - from + 1 }, (_, index) => from + index)
    Promise.all(wanted.map((page) => ask({ offset: page * PAGE }))).then(
      (found) => {
        if (outdated) return
        setTrouble('')
        setLoaded((old) => {
          const pages = new Map(old?.key === key ? old.pages : [])
          for (const page of found) pages.set(page.offset / PAGE, page)
          return { key, total: found[0]?.total ?? 0, columns: found[0]?.columns ?? [], pages }
        })
      },
      (problem) => outdated || setTrouble(explain(problem).message),
    )
    return () => {
      outdated = true
    }
  }, [key, from, to])

  /** Where a row is in this order. */
  async function placeOf(row: number): Promise<number | null> {
    for (const page of loaded?.key === key ? loaded.pages.values() : []) {
      const at = page.numbers.indexOf(row)
      if (at >= 0) return page.offset + at
    }
    const page = await ask({ around: row })
    const at = page.numbers.indexOf(row)
    return at < 0 ? null : page.offset + at
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: another order doesn't move the table to the row again
  useEffect(() => {
    if (!follow || chosen === null) return
    let outdated = false
    placeOf(chosen).then(
      (place) => outdated || place === null || reveal(place, true),
      () => {},
    )
    return () => {
      outdated = true
    }
  }, [id, chosen, follow])

  async function go(place: number) {
    const page = await ask({ offset: Math.floor(place / PAGE) * PAGE })
    const [row, values] = [page.numbers[place - page.offset], page.rows[place - page.offset]]
    if (row === undefined || !values) return
    onChoose(row, named(page.columns, values))
    reveal(place)
  }

  function press(event: KeyboardEvent) {
    const ends = { Home: 0, End: total - 1 }[event.key]
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: inSight, PageUp: -inSight }[event.key]
    if (!total || (ends === undefined && step === undefined) || event.ctrlKey || event.metaKey || event.altKey) return
    event.preventDefault()
    event.stopPropagation()
    void (async () => {
      if (ends !== undefined) return go(ends)
      const now = chosen === null ? null : await placeOf(chosen)
      return go(now === null ? first : Math.min(total - 1, Math.max(0, now + (step ?? 0))))
    })().catch(() => {}) // the server is gone, which the page says elsewhere
  }

  const all = loaded?.columns ?? []
  const columns = arranged(all)
  const widths = widthsOf(columns, loaded?.pages.values().next().value)
  const rows = Array.from({ length: Math.max(0, end - first) }, (_, index) => first + index)
  if (trouble) return <p className="p-3 text-bad">{trouble}</p>
  return (
    // biome-ignore lint/a11y/useSemanticElements: the table is inside. This is what the arrow keys act on
    <div
      ref={box}
      role="group"
      // biome-ignore lint/a11y/noNoninteractiveTabindex: the arrow keys go through the rows
      tabIndex={0}
      aria-label={label}
      aria-busy={loaded?.key !== key} // the rows are still those of the last order
      onKeyDown={press}
      className="table-box min-h-0 flex-1 overflow-auto bg-card"
    >
      <table
        aria-rowcount={loaded?.total}
        className="table-fixed border-separate border-spacing-0 text-xs"
        style={{ width: `${widths.reduce((sum, width) => sum + width, 0)}ch`, minWidth: '100%' }}
      >
        <colgroup>
          {columns.map(({ name }, index) => (
            <col key={name} style={{ width: `${widths[index]}ch` }} />
          ))}
        </colgroup>
        <thead>
          <tr>
            {columns.map((column) => (
              <Head
                key={column.name}
                column={column}
                sorted={sort === column.name ? (down ? 'descending' : 'ascending') : undefined}
                onSort={() => setOrder(next(column.name, { sort, down }))}
              />
            ))}
          </tr>
        </thead>
        <tbody>
          {first > 0 && <tr style={{ height: first * ROW }} />}
          {rows.map((place) => {
            const page = loaded?.pages.get(Math.floor(place / PAGE))
            const row = page?.numbers[place - page.offset]
            const values = page?.rows[place - page.offset]
            const active = row !== undefined && row === chosen
            return (
              <tr
                key={place}
                aria-rowindex={place + 1}
                aria-current={active || undefined}
                onClick={() => values && row !== undefined && onChoose(row, named(all, values))}
                className={active ? 'bg-brand/20' : 'hover:bg-hover'}
                style={{ height: ROW }}
              >
                {columns.map(({ name, kind, at }) => (
                  <td
                    key={name}
                    className={`truncate border-line/60 border-b px-2 ${isNumber(kind) ? 'text-right tabular-nums' : ''}`}
                  >
                    {values ? valueText(values[at]) : ''}
                  </td>
                ))}
              </tr>
            )
          })}
          {end < total && <tr style={{ height: (total - end) * ROW }} />}
        </tbody>
      </table>
    </div>
  )
}

const isNumber = (kind: string) => kind === 'number' || kind === 'whole'

/** Where an object is. The picture shows that better, so these columns come after the measurements. */
export const POSITION = ['x', 'y', 'left', 'top', 'right', 'bottom']

type Placed = Column & { /** Its place in the answer */ at: number }

function arranged(columns: Column[]): Placed[] {
  const placed = columns.map((column, at) => ({ ...column, at }))
  const isPosition = ({ name }: Column) => POSITION.includes(name)
  return [...placed.filter((column) => !isPosition(column)), ...placed.filter(isPosition)]
}

const named = (columns: Column[], values: JsonValue[]): Values =>
  Object.fromEntries(columns.map(({ name }, at) => [name, values[at]]))

/** First from large to small, which is what people look for, then the other way round, then as it was. */
function next(name: string, { sort, down }: Order): Order {
  if (sort !== name) return { sort: name, down: true }
  return down ? { sort: name } : {}
}

const WIDEST = 32 // characters

/** Wide enough for the name and for what the first rows have. One "ch" is the width of a digit. */
function widthsOf(columns: Placed[], page: RowsPage | undefined): number[] {
  return columns.map((column) => {
    const head = nameOf(column).length + (column.unit ? unitText(column.unit).length + 1 : 0) + 1
    const longest = page?.rows.reduce((most, row) => Math.max(most, valueText(row[column.at]).length), 0) ?? 0
    return Math.min(WIDEST, Math.max(head + 2, longest, 4)) + 3 // with room for an arrow
  })
}

type HeadProps = { column: Column; sorted: 'ascending' | 'descending' | undefined; onSort: () => void }

function Head({ column, sorted, onSort }: HeadProps) {
  const { name, unit, kind } = column
  const Arrow = sorted === 'ascending' ? ArrowUp : ArrowDown
  return (
    <th
      aria-sort={sorted}
      className="sticky top-0 z-[1] border-line border-b bg-panel p-0 font-medium"
      style={{ height: HEAD }}
    >
      <button
        type="button"
        data-tip={t('table.sort', { name })}
        onClick={onSort}
        className={`flex size-full items-center gap-1 px-2 hover:bg-hover ${isNumber(kind) ? 'justify-end' : ''}`}
      >
        <span className="truncate">{nameOf(column)}</span>
        {unit && <span className="shrink-0 font-normal text-faint">{unitText(unit)}</span>}
        {sorted && <Arrow size={12} aria-hidden="true" className="shrink-0 text-brand" />}
      </button>
    </th>
  )
}

/** A table with one row is easier to read from top to bottom. */
export function OneRow({ id, columns }: { id: string; columns: Column[] }) {
  const { value: page, trouble } = useAnswer(id, () => rowsOf(id, { limit: 1 }))
  const values = page?.rows[0] ?? []
  if (trouble) return <p className="p-3 text-bad">{trouble.message}</p>
  return (
    <dl className="table-box min-h-0 flex-1 overflow-auto bg-card py-1">
      {(page?.columns ?? columns).map((column, at) => (
        <div
          key={column.name}
          className="flex items-baseline justify-between gap-4 border-line/60 border-b px-3 py-1.5"
        >
          <dt className="text-soft">{nameOf(column)}</dt>
          <dd className="text-right font-medium tabular-nums">{valueWithUnit(values[at], column)}</dd>
        </div>
      ))}
    </dl>
  )
}
