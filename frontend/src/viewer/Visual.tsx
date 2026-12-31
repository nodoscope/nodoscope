import { lazy, Suspense, useEffect, useMemo } from 'react'
import { useShallow } from 'zustand/react/shallow'
import { rowsOf } from '../api/artifacts'
import type { Column, ResultItem, Rows } from '../api/contracts.gen'
import { DownloadLink } from '../canvas/Preview'
import { SmallPicture } from '../canvas/SmallPicture'
import { countedIn, imageBelow, sizeOf } from '../graph/shown'
import { t } from '../i18n'
import { countOf, nameOf, rasterText, valueText, valueWithUnit } from '../i18n/units'
import { useFlow } from '../store/flow'
import { say } from '../store/screen'
import { useStatus } from '../store/status'
import { choose, useChoices } from '../store/viewer'
import { useAnswer } from '../ui/answer'
import { Box } from '../ui/Box'
import { useAbout } from './about'
import { usualColumn } from './colours'
import { Grid, POSITION } from './Grid'
import { Classes, Legend } from './Legend'
import { Age } from './Notices'
import { Facts } from './Others'
import { Split } from './Split'
import { useStage } from './stageState'
import { Tools } from './Tools'

const load = () => import('./Picture')
const Picture = lazy(load)

/** So that the first look at a result doesn't wait for it. */
export function preparePicture() {
  const soon = window.requestIdleCallback ?? ((work: () => void) => setTimeout(work, 1500))
  soon(() => void load().catch(() => {}))
}

const PAGE = 200 // the same pages as in the table

/** Everything that belongs on an image: the image itself, labels, and objects with their table. */
export function Visual({ node, item }: { node: string; item: ResultItem }) {
  const shown = useStatus((status) => status.shown)
  const raster = sizeOf(item)
  const plain = item.type === 'File'
  const own = plain || item.type === 'Image'
  const below = useFlow(useShallow((flow) => (own || !raster ? null : imageBelow(flow.graph, shown, node, raster))))
  const from = own ? node : (below?.node ?? null)
  const picture = useAbout(own ? item.id : (below?.item.id ?? null))
  const found = useAbout(item.type === 'Labels' ? item.id : null)
  const classes = found?.about.classes ?? []
  const hide = useChoices(({ hidden }) =>
    classes.flatMap(({ name }, at) => (hidden.includes(name) ? [at + 1] : [])).join(','),
  )
  const labels = useMemo(() => found && { ...found, look: { hide: hide || undefined } }, [found, hide])
  const look = useChoices((choices) => (from ? choices.looks[from] : undefined))
  const wanted = useChoices((choices) => choices.columns[node])
  const missing = useStage((stage) => stage.missing)
  useSlowNotice()

  const { width = 0, height = 0 } = raster ?? picture?.about ?? {}
  const size = useMemo(() => ({ width, height }), [width, height])
  const image = useMemo(() => picture && { ...picture, look }, [picture, look])
  const rows = item.rows
  const name = wanted ?? usualColumn(rows?.columns ?? [])
  const column = rows?.columns.find((each) => each.name === name) ?? null
  const regions = item.type === 'Regions'
  const objects = useMemo(
    () => rows && { id: item.id, count: rows.count, column, named: regions },
    [item.id, rows, column, regions],
  )
  const counted = countedIn(item, shown[node]?.outputs ?? {})
  const facts = [countOf(item), raster && rasterText(raster, own), plain && item.name]
  const label = facts.filter(Boolean).join(' · ')

  const view = (
    <>
      <Tools node={plain ? null : from} about={picture?.about ?? null} found={!own} ruler={!plain}>
        <Age node={node} />
      </Tools>
      {missing && <Simple node={node} item={item} label={label} />}
      <Suspense fallback={<div className="min-h-0 flex-1" />}>
        {width > 0 && !missing && (
          <Picture
            size={size}
            pixel={raster?.pixel_size ?? null}
            image={image}
            labels={labels}
            objects={objects}
            inside={counted}
            label={label}
            plain={plain}
            tip={(id, row) => <About id={id} row={row} column={column} regions={regions} />}
          />
        )}
      </Suspense>
      {classes.length > 0 && <Classes classes={classes} />}
    </>
  )
  return (
    <>
      {rows ? <WithTable node={node} item={item} rows={rows} column={column} picture={view} /> : view}
      <Facts text={label}>{plain && <DownloadLink node={node} item={item} />}</Facts>
    </>
  )
}

const SIMPLE = 2048 // pixels

/** For a browser that can't use the graphics chip. */
function Simple({ node, item, label }: { node: string; item: ResultItem; label: string }) {
  const overlay = useChoices((choices) => choices.overlay)
  return (
    <>
      <Box look="plain" className="mx-2 mb-2" text={t('viewer.noGraphics')} />
      <div role="img" aria-label={label} className="picture min-h-0 flex-1">
        <SmallPicture node={node} item={item} pixels={SIMPLE} overlay={overlay} />
      </div>
    </>
  )
}

type WithTableProps = {
  node: string
  item: ResultItem
  rows: Rows
  column: Column | null
  picture: React.ReactNode
}

/** The picture and the table of its objects. A click in one of them shows the object in the other. */
function WithTable({ node, item, rows, column, picture }: WithTableProps) {
  const chosen = useChoices((choices) => (choices.chosen?.id === item.id ? choices.chosen : null))
  const both = (
    <>
      {picture}
      <Legend node={node} id={item.id} count={rows.count} columns={rows.columns} column={column} />
    </>
  )
  return (
    <Split picture={both}>
      <Grid
        id={item.id}
        columns={rows.columns}
        label={t(item.type === 'Regions' ? 'viewer.table.regions' : 'viewer.table')}
        chosen={chosen?.row ?? null}
        follow={chosen?.from === 'picture'}
        onChoose={(row) => choose({ id: item.id, row, from: 'table' })}
      />
    </Split>
  )
}

const LEFT_OUT = ['object', 'item', ...POSITION]
const SHOWN = 5

/** The first measurements of the object under the pointer. */
function About({ id, row, column, regions }: { id: string; row: number; column: Column | null; regions: boolean }) {
  const offset = Math.floor(row / PAGE) * PAGE
  const { value: page } = useAnswer(`${id} ${offset}`, () => rowsOf(id, { offset, limit: PAGE }))
  const values = page?.rows[page.numbers.indexOf(row)]
  if (!page || !values) return <span>…</span>
  const all = page.columns.map((each, at) => ({ column: each, value: values[at] }))
  const coloured = all.find((each) => each.column.name === column?.name)
  // The number that the table has too. An object that was missed has none.
  const own = all.find((each) => each.column.name === (regions ? 'region' : 'object'))
  const number = own ? own.value : row + 1
  const name = regions ? valueText(number) : typeof number === 'number' && t('viewer.object', { n: number })
  const title = [name, coloured && valueWithUnit(coloured.value, coloured.column)]
  const others = all
    .filter((each) => !LEFT_OUT.includes(each.column.name) && each !== coloured && each !== own)
    .slice(0, SHOWN)
  return (
    <>
      <strong className="block">{title.filter(Boolean).join(' · ')}</strong>
      <dl className="grid grid-cols-[auto_auto] gap-x-3">
        {others.map((each) => (
          <div key={each.column.name} className="contents">
            <dt className="opacity-75">{nameOf(each.column)}</dt>
            <dd className="text-right tabular-nums">{valueWithUnit(each.value, each.column)}</dd>
          </div>
        ))}
      </dl>
    </>
  )
}

const TOLD = 'nodoscope.slow'

/** Once per browser: without the graphics chip, large pictures move slowly, and the user can often change that. */
function useSlowNotice() {
  const slow = useStage((stage) => stage.slow)
  useEffect(() => {
    if (!slow || localStorage.getItem(TOLD)) return
    localStorage.setItem(TOLD, 'yes')
    say('info', t('viewer.slow'), { hint: t('viewer.slow.hint') })
  }, [slow])
}
