import { ChevronDown, ChevronLeft, ChevronRight, Search, TriangleAlert } from 'lucide-react'
import { type KeyboardEvent, useEffect, useMemo, useState } from 'react'
import type { NodeState } from '../api/contracts.gen'
import { keysOf } from '../canvas/keys'
import { count, show, t } from '../i18n'
import { neighbour, useItems } from '../store/items'
import { useStatus, watchItem } from '../store/status'
import { Button } from '../ui/Button'
import { lookOfState } from '../ui/icons'
import { Popover } from '../ui/Popover'
import { useRows } from '../ui/rows'

type Odd = 'failed' | 'warned'

const ODD = ['failed', 'warned'] as const
const ONLY = { failed: 'item.onlyFailed', warned: 'item.onlyWarned' } as const

/** Which images need a look, so that nobody has to go through all of them. */
function useOdd(): (Odd | null)[] {
  const { keys, states, warnings } = useItems()
  return useMemo(
    () => keys.map((key, at) => (states[at] === 'failed' ? 'failed' : warnings[key] ? 'warned' : null)),
    [keys, states, warnings],
  )
}

/** Goes through the photos, wells or tiles of a workflow. */
export function Items() {
  const keys = useItems((items) => items.keys)
  const item = useStatus((status) => status.item)
  const odd = useOdd().filter(Boolean).length
  if (keys.length < 2) return null
  const at = keys.indexOf(item ?? '')
  return (
    <div className="flex h-9 shrink-0 items-center gap-1 border-line border-b px-1.5">
      <Button
        icon={ChevronLeft}
        small
        look="plain"
        tip={t('item.before')}
        keys={keysOf('before')}
        disabled={at <= 0}
        onClick={() => neighbour(-1)}
      />
      <Popover
        label={t('item.list')}
        width={320}
        button={(target) => (
          <button
            type="button"
            {...target}
            data-tip={t('item.list')}
            className="flex h-7 min-w-0 flex-1 items-center gap-2 rounded-md border border-line bg-card px-2 hover:bg-hover"
          >
            <span className="min-w-0 flex-1 truncate text-left font-medium">{item}</span>
            {odd > 0 && (
              <span
                role="img"
                aria-label={count('item.odd', odd)}
                data-tip={count('item.odd', odd)}
                className="flex shrink-0 items-center gap-1 text-soft tabular-nums"
              >
                <TriangleAlert size={13} aria-hidden="true" className="text-stale" />
                {show(odd)}
              </span>
            )}
            <span className="shrink-0 text-faint tabular-nums">
              {at < 0 ? count('item.others', keys.length) : t('of', { done: at + 1, total: keys.length })}
            </span>
            <ChevronDown size={14} aria-hidden="true" className="shrink-0 text-faint" />
          </button>
        )}
      >
        {(close) => <List close={close} />}
      </Popover>
      <Button
        icon={ChevronRight}
        small
        look="plain"
        tip={t('item.next')}
        keys={keysOf('next')}
        disabled={at === keys.length - 1}
        onClick={() => neighbour(1)}
      />
    </div>
  )
}

/** In the same place, for what isn't about one of them: a chart, or a map of all photos. */
export function Together({ n }: { n: number }) {
  const keys = useItems((items) => items.keys)
  if (keys.length < 2) return null
  return (
    <p className="flex h-9 shrink-0 items-center border-line border-b px-3.5 text-soft">{count('item.together', n)}</p>
  )
}

const ROW = 28 // pixels

function List({ close }: { close: () => void }) {
  const { keys, states } = useItems()
  const item = useStatus((status) => status.item)
  const odd = useOdd()
  const [query, setQuery] = useState('')
  const [only, setOnly] = useState<Odd[]>([])
  const found = useMemo(() => {
    const part = query.trim().toLowerCase()
    const all = keys.map((key, at) => ({ key, state: states[at] ?? 'waiting', kind: odd[at] ?? null }))
    return all.filter(
      ({ key, kind }) => key.toLowerCase().includes(part) && (!only.length || (kind && only.includes(kind))),
    )
  }, [keys, states, odd, query, only])
  const [at, setAt] = useState(() => Math.max(0, keys.indexOf(item ?? '')))
  const { box, first, end, reveal } = useRows(found.length, ROW)

  // biome-ignore lint/correctness/useExhaustiveDependencies: only when it opens
  useEffect(() => reveal(at, true), [])

  const take = (key: string | undefined) => {
    if (key === undefined) return
    watchItem(key)
    close()
  }
  const go = (to: number) => {
    const next = Math.min(found.length - 1, Math.max(0, to))
    setAt(next)
    reveal(next)
  }
  function press(event: KeyboardEvent) {
    if (event.key === 'ArrowDown') go(at + 1)
    else if (event.key === 'ArrowUp') go(at - 1)
    else if (event.key === 'Enter') take(found[at]?.key)
    else return
    event.preventDefault()
  }

  return (
    <>
      <div className="flex items-center gap-2 border-line border-b px-2.5">
        <Search size={14} aria-hidden="true" className="text-faint" />
        <input
          // biome-ignore lint/a11y/noAutofocus: the window was opened to look for an item
          autoFocus
          value={query}
          placeholder={t('item.search')}
          aria-label={t('item.search')}
          onChange={(event) => {
            setQuery(event.target.value)
            setAt(0)
          }}
          onKeyDown={press}
          className="h-9 min-w-0 flex-1 bg-transparent outline-none placeholder:text-faint"
        />
      </div>
      {odd.some(Boolean) && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-line border-b px-2.5 py-1.5 text-soft">
          {ODD.filter((kind) => odd.includes(kind)).map((kind) => (
            <label key={kind} className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={only.includes(kind)}
                onChange={(event) => {
                  setOnly(event.target.checked ? [...only, kind] : only.filter((each) => each !== kind))
                  setAt(0)
                }}
              />
              {count(ONLY[kind], odd.filter((each) => each === kind).length)}
            </label>
          ))}
        </div>
      )}
      <div ref={box} className="max-h-80 min-h-0 overflow-y-auto p-1">
        <ul className="relative" style={{ height: found.length * ROW }}>
          {found.slice(first, end).map(({ key, state, kind }, index) => (
            <li key={key} className="absolute inset-x-0" style={{ top: (first + index) * ROW }}>
              <button
                type="button"
                tabIndex={-1}
                aria-current={key === item || undefined}
                onClick={() => take(key)}
                className={`flex h-7 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-hover ${
                  first + index === at ? 'bg-hover' : ''
                } ${key === item ? 'font-semibold' : ''}`}
              >
                <State state={state} warned={kind === 'warned'} />
                <span className="truncate">{key}</span>
              </button>
            </li>
          ))}
        </ul>
        {!found.length && <p className="px-2 pb-2 text-soft">{t('item.none')}</p>}
      </div>
    </>
  )
}

function State({ state, warned }: { state: NodeState; warned: boolean }) {
  const { icon: Icon, colour, text, spins } = lookOfState(state, warned)
  return (
    <span role="img" aria-label={t(text)} className={`shrink-0 ${colour}`}>
      <Icon size={14} aria-hidden="true" className={spins ? 'animate-spin' : ''} />
    </span>
  )
}
