import { RotateCcw } from 'lucide-react'
import { type KeyboardEvent, memo, useId, useState } from 'react'
import { useShallow } from 'zustand/react/shallow'
import type { JsonValue, ModelCard, Param } from '../../api/contracts.gen'
import { isDrawn } from '../../graph/catalog'
import { originOf } from '../../graph/connect'
import { stepOf } from '../../graph/types'
import { t } from '../../i18n'
import { unitText } from '../../i18n/units'
import { setParam } from '../../store/actions'
import { useFlow } from '../../store/flow'
import { useLibrary } from '../../store/library'
import { useCard } from '../../store/models'
import { useStatus } from '../../store/status'
import { usesKeys } from '../../ui/focus'
import { Several } from '../../ui/Several'
import { Switch } from '../../ui/Switch'
import { DrawControl } from './DrawControl'
import { parseNumber, showNumber, stepped, within } from './numbers'

type Change = (value: JsonValue) => void
type ControlProps<T> = { id: string; param: Param; value: T; change: Change }
type Columns = { node: string; together: boolean }

type FieldProps = {
  node: string
  param: Param
  /** undefined: the user hasn't changed it */
  given: JsonValue | undefined
  /** For a column: does the node get the tables of all images at once? */
  together?: boolean
}

/** One setting of a node. */
export const Field = memo(function Field({ node, param, given, together }: FieldProps) {
  return (
    <Setting
      node={node}
      param={param}
      value={given === undefined ? param.default : given}
      // What somebody has drawn must not go away with one click.
      changed={given !== undefined && !isDrawn(param)}
      change={(next) => setParam(node, param.name, next)}
      together={together}
    />
  )
})

type SettingProps = {
  param: Param
  value: JsonValue
  change: Change
  /** It can go back to its default */
  changed?: boolean
  node?: string
  together?: boolean
}

/** The name of a setting, and something to change it with. */
export function Setting({ param, value, change, changed = false, node = '', together = false }: SettingProps) {
  const id = useId()
  const tall = param.kind === 'text' && param.lines > 1
  return (
    <div className={`group/field flex gap-2 px-3 py-0.5 ${tall ? 'flex-col' : 'items-center'}`}>
      <div className={`relative flex items-center ${tall ? '' : 'w-[38%] shrink-0'}`}>
        <label htmlFor={id} data-tip={param.help || undefined} className="min-w-0 break-words text-soft leading-tight">
          {param.label}
        </label>
        {changed && (
          <button
            type="button"
            aria-label={t('field.reset.name', { name: param.label })}
            data-tip={t('field.reset')}
            onClick={() => {
              change(param.default)
              if (usesKeys()) document.getElementById(id)?.focus() // this button goes away
            }}
            className="nodrag absolute right-0 bg-card pl-1 text-faint opacity-0 hover:text-ink focus-visible:opacity-100 group-hover/field:opacity-100"
          >
            <RotateCcw size={11} aria-hidden="true" />
          </button>
        )}
      </div>
      <div className="nodrag nopan min-w-0 flex-1">
        <Control id={id} node={node} together={together} param={param} value={value} change={change} />
      </div>
    </div>
  )
}

function Control({ node, together, value, ...rest }: ControlProps<JsonValue> & Columns) {
  const { param } = rest
  if (param.kind === 'number' || param.kind === 'whole')
    return <NumberControl node={node} value={value as number | null} {...rest} />
  if (param.kind === 'switch') return <Switch id={rest.id} value={value === true} change={rest.change} />
  if (param.kind === 'choice') return <ChoiceControl value={value as string | null} {...rest} />
  if (isDrawn(param)) return <DrawControl id={rest.id} node={node} param={param} value={value} />
  const from = { node, together }
  if (param.kind === 'column') return <ColumnControl value={value as string | null} {...from} {...rest} />
  if (param.kind === 'columns') return <ColumnsControl value={(value as string[] | null) ?? []} {...from} {...rest} />
  if (param.kind === 'classes') return <ClassesControl node={node} value={(value as string[] | null) ?? []} {...rest} />
  return <TextControl value={(value as string | null) ?? ''} {...rest} />
}

/** The card of the model that a setting belongs to. */
function useCardOf(node: string, { of }: Param): ModelCard | null {
  const id = useFlow((flow) => (of ? stepOf(flow.graph, node)?.data.params[of] : undefined))
  return useCard(typeof id === 'string' ? id : '')
}

export function NumberControl({
  node = '',
  id,
  param,
  value,
  change,
}: ControlProps<number | null> & { node?: string }) {
  const [typed, setTyped] = useState<string | null>(null)
  const card = useCardOf(node, param)
  const known = param.usual === null ? undefined : card?.[param.usual as keyof ModelCard]
  const usual = typeof known === 'number' ? known : null // what counts as long as the field is empty
  const limits = { min: param.min, max: param.max, step: param.step, whole: param.kind === 'whole' }
  const wrong = typed !== null && parseNumber(typed) === undefined

  function finish() {
    if (typed === null) return
    const number = parseNumber(typed)
    setTyped(null)
    if (number === undefined) return // not a number: the old value comes back
    if (number !== null) change(within(number, limits))
    else change(param.optional ? null : param.default)
  }

  function press(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Enter') finish()
    else if (event.key === 'Escape') setTyped(null)
    else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault()
      const now = typed === null ? value : parseNumber(typed)
      setTyped(null)
      change(stepped(now ?? usual ?? param.min ?? 0, event.key === 'ArrowUp', event.shiftKey ? 10 : 1, limits))
    }
  }

  return (
    <div className="flex items-center gap-1.5">
      {param.slider && param.min !== null && param.max !== null && (
        <input
          type="range"
          aria-label={param.label}
          tabIndex={-1}
          min={param.min}
          max={param.max}
          step={param.step ?? 'any'}
          value={value ?? param.min}
          onChange={(event) => change(Number(event.target.value))}
          className="h-4 min-w-0 flex-1"
        />
      )}
      <input
        id={id}
        type="text"
        inputMode="decimal"
        autoComplete="off"
        spellCheck={false}
        value={typed ?? (value === null ? '' : showNumber(value))}
        placeholder={usual !== null ? showNumber(usual) : t(param.optional ? 'field.empty' : 'field.needed')}
        aria-invalid={wrong}
        onChange={(event) => setTyped(event.target.value)}
        onFocus={(event) => event.target.select()}
        onBlur={finish}
        onKeyDown={press}
        className={`field text-right tabular-nums ${param.slider ? 'max-w-13' : ''}`}
      />
      {param.unit && <span className="shrink-0 text-faint">{unitText(param.unit)}</span>}
    </div>
  )
}

function ChoiceControl({ id, param, value, change }: ControlProps<string | null>) {
  const known = param.choices.some((choice) => choice.value === value)
  return (
    <select id={id} value={value ?? ''} onChange={(event) => change(event.target.value || null)} className="field">
      {(param.optional || value === null) && <option value="">{t('field.empty')}</option>}
      {!known && value !== null && <option value={value}>{value}</option>}
      {param.choices.map((choice) => (
        <option key={choice.value} value={choice.value}>
          {choice.label}
        </option>
      ))}
    </select>
  )
}

function TextControl({ id, param, value, change, onTyping }: ControlProps<string> & { onTyping?: SetTyping }) {
  const [typed, setTyped] = useState<string | null>(null)
  const finish = () => {
    if (typed !== null && typed !== value) change(typed || (param.optional ? null : ''))
    setTyped(null)
  }
  const shared = {
    id,
    value: typed ?? value,
    placeholder: param.optional ? t('field.empty') : undefined,
    onFocus: () => onTyping?.(true),
    onBlur: () => {
      finish()
      onTyping?.(false)
    },
    className: 'field nowheel',
    spellCheck: false,
  }
  if (param.lines > 1) {
    return <textarea {...shared} rows={param.lines} onChange={(event) => setTyped(event.target.value)} />
  }
  return (
    <input
      {...shared}
      type="text"
      onChange={(event) => setTyped(event.target.value)}
      onKeyDown={(event) => {
        if (event.key === 'Enter') finish()
        else if (event.key === 'Escape') setTyped(null)
      }}
    />
  )
}

const ITEM = 'item'

type SetTyping = (typing: boolean) => void

/** The columns of the table that arrives at an input. Known only after the node before it has run once. */
function useColumns({ of, numbers }: Param, { node, together }: Columns): string[] {
  const catalog = useLibrary((library) => library.catalog)
  const lights = useStatus((status) => status.check?.lights)
  const from = useFlow(useShallow((flow) => originOf(catalog, flow.graph, { node, port: of ?? '' }, lights)))
  const items = useStatus((status) => from && status.shown[from.node]?.outputs[from.port])
  const columns = items?.[0]?.rows?.columns ?? []
  const names = columns
    .filter(({ kind }) => (numbers ? kind === 'number' || kind === 'whole' : kind !== 'shape'))
    .map(({ name }) => name)
  // The names of the images are no column of their tables, but this node can tell the tables apart.
  const apart = together && !numbers && names.length > 0 && items?.[0]?.key !== 'all' && !names.includes(ITEM)
  return apart ? [ITEM, ...names] : names
}

function ColumnControl({ id, param, value, change, ...from }: ControlProps<string | null> & Columns) {
  const columns = useColumns(param, from)
  const [typing, setTyping] = useState(false)
  if (typing || !columns.length) {
    // Before the first run the name can be typed. If the columns arrive meanwhile, nobody takes the field away.
    const free = { ...param, optional: true, lines: 1 }
    const take = (next: JsonValue) => change(next || null)
    return <TextControl id={id} param={free} value={value ?? ''} change={take} onTyping={setTyping} />
  }
  const known = value === null || columns.includes(value)
  return (
    <select
      id={id}
      value={value ?? ''}
      aria-invalid={!known}
      onChange={(event) => change(event.target.value || null)}
      className="field"
    >
      <option value="">{param.optional ? t('field.empty') : t('field.choose')}</option>
      {!known && <option value={value ?? ''}>{value}</option>}
      {columns.map((name) => (
        <option key={name} value={name}>
          {name}
        </option>
      ))}
    </select>
  )
}

function ColumnsControl({ id, param, value, change, ...from }: ControlProps<string[]> & Columns) {
  const columns = useColumns(param, from)
  const [typing, setTyping] = useState(false)
  if (typing || !columns.length) {
    const free = { ...param, optional: true, lines: 1 }
    const read = (text: JsonValue) =>
      String(text ?? '')
        .split(',')
        .map((name) => name.trim())
        .filter(Boolean)
    const take = (text: JsonValue) => change(read(text).length ? read(text) : null)
    return <TextControl id={id} param={free} value={value.join(', ')} change={take} onTyping={setTyping} />
  }
  return (
    <Several
      id={id}
      label={param.label}
      names={columns}
      chosen={value}
      nothing={t('field.empty')}
      onChange={(names) => change(names.length ? names : null)}
    />
  )
}

/** Some of what a model can find. None of them means all. */
function ClassesControl({ node, id, param, value, change }: ControlProps<string[]> & { node: string }) {
  const card = useCardOf(node, param)
  return (
    <Several
      id={id}
      label={param.label}
      names={card?.classes.filter(Boolean) ?? []}
      chosen={value}
      nothing={t('field.all')}
      onChange={(names) => change(names.length ? names : null)}
    />
  )
}
