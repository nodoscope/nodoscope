import { FileText } from 'lucide-react'
import { pageOf, valuesOf } from '../api/artifacts'
import type { ResultItem } from '../api/contracts.gen'
import { DownloadLink } from '../canvas/Preview'
import { t } from '../i18n'
import { countOf } from '../i18n/units'
import { useStatus, watchItem } from '../store/status'
import { choose, useChoices } from '../store/viewer'
import { useAnswer } from '../ui/answer'
import { Grid, OneRow, type Values } from './Grid'

// Results that aren't pictures.

const ITEM = 'item' // the column that says which image a row is about

const isSheet = (item: ResultItem): boolean => /\.(csv|xlsx)$/i.test(item.name)

/** With rows that can be shown: a table, or a file with one. */
export const isTable = (item: ResultItem): boolean => item.rows !== null || (item.type === 'File' && isSheet(item))

/** If the rows of a table are about images, a click on a row shows that image everywhere. */
export function TableView({ node, item }: { node: string; item: ResultItem }) {
  const { id, name, rows } = item
  const { columns = [], count: total = 0 } = rows ?? {}
  const watched = useStatus((status) => status.item)
  const chosen = useChoices((choices) => choices.chosen)
  const about = columns.some((column) => column.name === ITEM)
  const { value: items } = useAnswer(about ? id : null, () => valuesOf(id, ITEM))
  const mine = chosen?.id === id ? chosen : null
  const row = about ? (items?.indexOf(watched) ?? -1) : (mine?.row ?? -1)
  const pick = (at: number, values: Values) => {
    choose({ id, row: at, from: 'table' })
    if (about && typeof values[ITEM] === 'string') watchItem(values[ITEM])
  }
  return (
    <>
      {total === 1 && columns.length > 3 ? (
        <OneRow id={id} columns={columns} />
      ) : (
        <Grid
          id={id}
          columns={rows && columns}
          label={name || t('type.Table')}
          chosen={row < 0 ? null : row}
          follow={about && !mine}
          onChoose={pick}
        />
      )}
      <Facts text={countOf(item) ?? name}>{!rows && <DownloadLink node={node} item={item} />}</Facts>
    </>
  )
}

export const Facts = ({ text, children }: { text: string; children?: React.ReactNode }) => (
  <footer className="flex h-7 shrink-0 items-center gap-2 border-line border-t px-2.5 text-faint text-xs">
    <span className="min-w-0 flex-1 truncate" data-tip={text}>
      {text}
    </span>
    {children}
  </footer>
)

/** Such as a report. It can't run or load anything, and a link opens a new tab. The server has the same rules. */
export const PageView = ({ node, item }: { node: string; item: ResultItem }) => (
  <>
    <iframe
      key={item.id}
      title={item.name}
      src={pageOf(item.id)}
      sandbox="allow-popups allow-popups-to-escape-sandbox"
      className="min-h-0 w-full flex-1 bg-white"
    />
    <Facts text={item.name}>
      <DownloadLink node={node} item={item} />
    </Facts>
  </>
)

export const FileView = ({ node, item }: { node: string; item: ResultItem }) => (
  <div className="flex flex-col items-start gap-3 p-4">
    <p className="flex items-center gap-3">
      <FileText size={28} aria-hidden="true" className="shrink-0 text-faint" />
      <span className="min-w-0 select-text break-words font-medium">{item.name}</span>
    </p>
    <p className="text-faint">{t('file.unseen')}</p>
    <DownloadLink node={node} item={item} named />
  </div>
)
