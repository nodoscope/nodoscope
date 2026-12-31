import { ChevronDown, Search } from 'lucide-react'
import { useState } from 'react'
import { t } from '../i18n'
import { Button } from './Button'
import { Popover } from './Popover'

type Props = {
  id: string
  label: string
  names: string[]
  chosen: string[]
  /** What it means if nothing is chosen */
  nothing: string
  /** Gets them in the order of `names` */
  onChange: (chosen: string[]) => void
}

const MANY = 12 // names from which on it is quicker to search

/** A button that says what is chosen, and opens a list in which several names can be ticked. */
export function Several({ id, label, names, chosen, nothing, onChange }: Props) {
  const text = chosen.join(', ')
  return (
    <Popover
      label={label}
      width={240}
      button={(target) => (
        <Button id={id} small className="w-full justify-start!" tip={text.length > 24 ? text : undefined} {...target}>
          <span className="min-w-0 flex-1 truncate text-left font-normal">{text || nothing}</span>
          <ChevronDown size={12} aria-hidden="true" className="shrink-0 text-faint" />
        </Button>
      )}
    >
      {() => <List names={names} chosen={chosen} onChange={onChange} />}
    </Popover>
  )
}

function List({ names, chosen, onChange }: Pick<Props, 'names' | 'chosen' | 'onChange'>) {
  const [query, setQuery] = useState('')
  const part = query.trim().toLowerCase()
  // What was chosen before may be gone from the list. It has to be there, or nobody could take it back.
  const all = [...names, ...chosen.filter((name) => !names.includes(name))]
  const found = all.filter((name) => name.toLowerCase().includes(part))
  const toggle = (name: string) => onChange(all.filter((each) => chosen.includes(each) !== (each === name)))
  return (
    <div className="nodrag nopan nowheel flex min-h-0 flex-col text-xs">
      {all.length > MANY && (
        <label className="flex items-center gap-2 border-line border-b px-2.5">
          <Search size={14} aria-hidden="true" className="text-faint" />
          <input
            // biome-ignore lint/a11y/noAutofocus: the list was opened to look for a name
            autoFocus
            value={query}
            placeholder={t('several.search')}
            aria-label={t('several.search')}
            onChange={(event) => setQuery(event.target.value)}
            className="h-8 min-w-0 flex-1 bg-transparent outline-none placeholder:text-faint"
          />
        </label>
      )}
      <div className="max-h-64 min-h-0 overflow-y-auto p-1">
        {found.map((name) => (
          <label key={name} className="flex min-h-7 items-center gap-2 rounded-md px-2 hover:bg-hover">
            <input type="checkbox" checked={chosen.includes(name)} onChange={() => toggle(name)} />
            <span className="min-w-0 break-words">{name}</span>
          </label>
        ))}
        {!found.length && <p className="px-2 py-1 text-soft">{t('several.none')}</p>}
      </div>
      {chosen.length > 0 && (
        <div className="flex border-line border-t p-1">
          <Button small look="plain" onClick={() => onChange([])}>
            {t('several.clear')}
          </Button>
        </div>
      )}
    </div>
  )
}
