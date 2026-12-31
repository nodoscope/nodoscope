import type { ReactNode } from 'react'
import type { Column, ShownClass } from '../api/contracts.gen'
import { count as countText, show, t } from '../i18n'
import { nameWithUnit } from '../i18n/units'
import { chooseColumn, onlyGroup, showGroups, toggleGroup, useChoices } from '../store/viewer'
import { useAnswer } from '../ui/answer'
import { Button } from '../ui/Button'
import { canColour, css, type Group, PLAIN, RAMP_CSS } from './colours'
import { coloursFor } from './found'
import { POSITION } from './Grid'

type Props = { node: string; id: string; count: number; columns: Column[]; column: Column | null }

/** What the colours of the outlines mean. A click on a group hides it. */
export function Legend({ node, id, count, columns, column }: Props) {
  const key = column && `${id} ${column.name}`
  const { value } = useAnswer(key, async () => (column ? coloursFor(id, column) : null))
  const possible = columns.filter((each) => canColour(each) && !POSITION.includes(each.name))
  if (!count) return null
  return (
    <div className="flex shrink-0 items-start gap-3 border-line border-t bg-panel px-2 py-1.5">
      <label className="flex shrink-0 items-center gap-1.5 text-soft">
        {t('legend.by')}
        <select
          value={column?.name ?? ''}
          onChange={(event) => chooseColumn(node, event.target.value)}
          className="field short max-w-32!"
        >
          <option value="">{t('legend.plain')}</option>
          {possible.map((each) => (
            <option key={each.name} value={each.name}>
              {nameWithUnit(each)}
            </option>
          ))}
        </select>
      </label>
      {!column && (
        <span className="flex h-6 items-center gap-1.5">
          <Swatch colour={css(PLAIN)} />
          <span className="tabular-nums">{show(count)}</span>
        </span>
      )}
      {column && value?.range && (
        <span className="flex h-6 min-w-0 max-w-96 flex-1 items-center gap-2 tabular-nums">
          {show(value.range.low)}
          <span className="h-2.5 min-w-8 flex-1 rounded-sm forced-color-adjust-none" style={{ background: RAMP_CSS }} />
          {show(value.range.high)}
        </span>
      )}
      {column && value?.groups && <Groups groups={value.groups} />}
    </div>
  )
}

const MOST = 40 // names in a note

/** What the colours of labels mean. The numbers are those of the objects. */
export function Classes({ classes }: { classes: ShownClass[] }) {
  const here = classes.filter(({ objects }) => objects)
  const others = classes.filter(({ objects }) => !objects).map(({ name }) => name)
  return (
    <div className="flex shrink-0 border-line border-t bg-panel px-2 py-1.5">
      <Groups groups={here.map(({ name, objects, colour }) => ({ name, paint: colour, count: objects }))} more={others}>
        {others.length > 0 && (
          <span
            data-tip={[...others.slice(0, MOST), ...(others.length > MOST ? ['…'] : [])].join(', ')}
            className="flex h-6 items-center px-1.5 text-soft"
          >
            {countText(here.length ? 'legend.others' : 'legend.none', others.length)}
          </span>
        )}
      </Groups>
    </div>
  )
}

/** `more`: groups that this image doesn't have, but maybe the next one. */
function Groups({ groups, more = [], children }: { groups: Group[]; more?: string[]; children?: ReactNode }) {
  const hidden = useChoices((choices) => choices.hidden)
  const names = [...groups.map(({ name }) => name), ...more]
  return (
    <ul className="flex max-h-19 min-w-0 flex-1 flex-wrap gap-x-1 overflow-y-auto">
      {groups.map(({ name, paint, count }) => {
        const off = hidden.includes(name)
        return (
          <li key={name}>
            <button
              type="button"
              aria-pressed={!off}
              data-tip={t(off ? 'legend.show' : 'legend.hide')}
              onClick={(event) => (event.shiftKey ? onlyGroup(name, names) : toggleGroup(name))}
              className={`flex h-6 items-center gap-1.5 rounded px-1.5 hover:bg-hover ${off ? 'text-faint line-through' : ''}`}
            >
              <Swatch colour={off ? 'transparent' : css(paint)} />
              {name || t('legend.empty')}
              <span className="text-soft tabular-nums">{show(count)}</span>
            </button>
          </li>
        )
      })}
      {children && <li>{children}</li>}
      {names.some((name) => hidden.includes(name)) && (
        <li>
          <Button small look="plain" onClick={() => showGroups(names)}>
            {t('legend.all')}
          </Button>
        </li>
      )}
    </ul>
  )
}

/** The dark edge is the same as in the picture, where it keeps light colours visible. */
export const Swatch = ({ colour }: { colour: string }) => (
  <span
    aria-hidden="true"
    className="size-3 shrink-0 rounded-full border border-black/50 forced-color-adjust-none"
    style={{ background: colour }}
  />
)
