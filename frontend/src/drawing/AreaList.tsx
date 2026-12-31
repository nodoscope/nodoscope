import { ChevronDown, ChevronRight, FlipHorizontal2, RotateCw, Trash2 } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { Area, JsonValue, Plots } from '../api/contracts.gen'
import { Setting } from '../canvas/fields/Field'
import { setting } from '../canvas/fields/setting'
import { count, t } from '../i18n'
import { Button } from '../ui/Button'
import { areaText, sidesText } from '../viewer/place'
import { areaOf, mirrored, turned } from './corners'
import { divided } from './plots'
import { type Base, type Drawn, inGaps } from './sheets'

type Actions = {
  /** Changes with the same `merge` shortly after each other are one step for undo */
  onChange: (how: (old: Area) => Area, merge?: string) => void
  onSpread: (everywhere: boolean) => void
  onRemove: () => void
}

type Props = Actions & {
  base: Base
  drawn: Drawn[]
  /** There are regions on other images */
  elsewhere: boolean
  chosen: Drawn | null
  onChoose: (area: Drawn) => void
}

/** All regions of an image. The chosen one shows what can be changed. */
export function AreaList({ base, drawn, elsewhere, chosen, onChoose, ...actions }: Props) {
  if (!drawn.length) {
    return <p className="p-3 text-soft">{t(elsewhere ? 'draw.areas.elsewhere' : 'draw.areas.about')}</p>
  }
  return (
    <ul aria-label={t('draw.areas.list')} className="min-h-0 flex-1 overflow-y-auto p-1">
      {drawn.map((each) => (
        <Item
          key={`${each.place.sheet} ${each.place.area}`}
          base={base}
          each={each}
          open={each === chosen}
          onChoose={onChoose}
          {...actions}
        />
      ))}
    </ul>
  )
}

type ItemProps = Actions & { base: Base; each: Drawn; open: boolean; onChoose: (area: Drawn) => void }

function Item({ base, each, open, onChoose, ...actions }: ItemProps) {
  const { area, number } = each
  const row = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (open) row.current?.scrollIntoView({ block: 'nearest' })
  }, [open])
  const { rows = 1, columns = 1 } = area.plots ?? {}
  const facts = [areaText(areaOf(area.corners), base.pixel), area.plots && count('count.plots', rows * columns)]
  const Arrow = open ? ChevronDown : ChevronRight
  return (
    <li ref={row} className={open ? 'rounded-md border border-line bg-card pb-2' : ''}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => onChoose(each)}
        className="flex h-8 w-full items-center gap-1.5 rounded-md px-1.5 text-left hover:bg-hover"
      >
        <Arrow size={14} aria-hidden="true" className="shrink-0 text-faint" />
        <span className="min-w-0 flex-1 truncate font-medium">{area.name?.trim() || number}</span>
        <span className="shrink-0 text-soft text-xs tabular-nums">{facts.filter(Boolean).join(' · ')}</span>
      </button>
      {open && (
        <div className="max-w-md">
          <Settings base={base} each={each} {...actions} />
        </div>
      )}
    </li>
  )
}

const FIRST: Plots = { rows: 2, columns: 4 } // so that everybody sees at once what it does
const several = { min: 1, max: 500, default: 1 }

function Settings({ base, each, onChange, onSpread, onRemove }: Actions & { base: Base; each: Drawn }) {
  const { area, everywhere } = each
  const { plots } = area
  const set = (name: keyof Plots) => (value: JsonValue) =>
    onChange((old) => ({ ...old, plots: { ...old.plots, [name]: value } }), `plots.${name}`)
  const rename = (value: JsonValue) =>
    onChange(({ name: _, ...old }) => (value ? { ...old, name: String(value) } : old))
  const divide = (on: JsonValue) => onChange(({ plots: _, ...old }) => (on ? { ...old, plots: FIRST } : old))
  const gap = { min: 0, default: 0, unit: base.ground ? 'm' : 'px', step: base.ground ? 0.1 : 1 }
  const first = divided(area, inGaps(base))?.[0]
  const names = [
    { value: 'A1', label: t('draw.names.A1') },
    { value: '1', label: t('draw.names.1') },
    { value: '101', label: t('draw.names.101') },
  ]
  return (
    <>
      <Setting
        param={setting('text', 'draw.name', { help: t('draw.name.help') })}
        value={area.name ?? ''}
        change={rename}
      />
      {area.corners.length === 4 && (
        <Setting param={setting('switch', 'draw.divide')} value={!!plots} change={divide} />
      )}
      {plots && (
        <>
          <Setting param={setting('whole', 'draw.rows', several)} value={plots.rows ?? 1} change={set('rows')} />
          <Setting
            param={setting('whole', 'draw.columns', several)}
            value={plots.columns ?? 1}
            change={set('columns')}
          />
          <Setting
            param={setting('number', 'draw.between.rows', gap)}
            value={plots.between_rows ?? 0}
            change={set('between_rows')}
          />
          <Setting
            param={setting('number', 'draw.between.columns', gap)}
            value={plots.between_columns ?? 0}
            change={set('between_columns')}
          />
          <p className={`px-3 py-0.5 text-xs ${first ? 'text-soft' : 'text-bad'}`}>
            {first ? t('draw.each', { size: sidesText(first.corners, base.pixel) }) : t('draw.noRoom')}
          </p>
          <Setting
            param={setting('choice', 'draw.names', { choices: names })}
            value={plots.names ?? 'A1'}
            change={set('names')}
          />
          <Setting
            param={setting('switch', 'draw.back', { help: t('draw.back.help') })}
            value={plots.back ?? false}
            change={set('back')}
          />
          <div className="flex flex-wrap gap-1 px-3 py-1">
            <Button icon={RotateCw} small tip={t('draw.turn.tip')} onClick={() => onChange(turned)}>
              {t('draw.turn')}
            </Button>
            <Button icon={FlipHorizontal2} small tip={t('draw.mirror.tip')} onClick={() => onChange(mirrored)}>
              {t('draw.mirror')}
            </Button>
          </div>
        </>
      )}
      {base.several && !base.ground && (
        <Setting
          param={setting('switch', 'draw.everywhere', { help: t('draw.everywhere.help') })}
          value={everywhere}
          change={(value) => onSpread(value === true)}
        />
      )}
      <div className="px-3 pt-1">
        <Button icon={Trash2} small onClick={onRemove}>
          {t('draw.remove')}
        </Button>
      </div>
    </>
  )
}
