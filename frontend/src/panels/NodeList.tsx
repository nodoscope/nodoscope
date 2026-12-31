import { CircleHelp, Plus, Search } from 'lucide-react'
import { type RefObject, useEffect, useRef, useState } from 'react'
import type { NodeInfo } from '../api/contracts.gen'
import { DRAGGED } from '../canvas/Canvas'
import { summaryOf } from '../graph/catalog'
import { search } from '../graph/search'
import { t } from '../i18n'
import { addFromList } from '../store/actions'
import { useLibrary } from '../store/library'
import { showAbout, useScreen } from '../store/screen'
import { Button } from '../ui/Button'
import { TYPE_ICON, typeInk } from '../ui/icons'
import { AboutNode } from './AboutNode'

/** All nodes, or what one of them does. The way back leads to the place in the list where that one is. */
export function Nodes() {
  const about = useScreen((screen) => screen.about)
  const info = useLibrary((library) => (about ? library.catalog.byId.get(about) : undefined))
  const [query, setQuery] = useState('')
  const last = useRef(about)
  useEffect(() => {
    if (about) last.current = about
  }, [about])
  return info ? <AboutNode info={info} /> : <NodeList query={query} setQuery={setQuery} last={last} />
}

type ListProps = { query: string; setQuery: (query: string) => void; last: RefObject<string | null> }

/** A click adds one next to the selected node, and they can be dragged to a place. */
function NodeList({ query, setQuery, last }: ListProps) {
  const catalog = useLibrary((library) => library.catalog)
  const found = search(catalog.nodes, query)
  const list = useRef<HTMLUListElement>(null)
  useEffect(() => {
    const entry = last.current && list.current?.querySelector<HTMLElement>(`[data-about="${last.current}"] button`)
    if (!entry) return
    entry.scrollIntoView({ block: 'center' })
    if (document.activeElement === document.body) entry.focus({ preventScroll: true })
  }, [last])
  return (
    <>
      <div className="relative p-2">
        <Search size={14} className="absolute top-3.5 left-4 text-faint" aria-hidden="true" />
        <input
          type="search"
          aria-label={t('node.search')}
          placeholder={t('node.search')}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            const [best] = found
            if (event.key === 'Enter' && query && best) addFromList(best)
            else if (event.key === 'Escape') setQuery('')
          }}
          className="field h-7! pl-7!"
        />
      </div>
      <ul ref={list} className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {found.map((info, index) => (
          <li key={info.id}>
            {!query && info.category !== found[index - 1]?.category && (
              <h2 className="px-1.5 pt-3 pb-1 text-2xs text-faint uppercase tracking-wide">{info.category}</h2>
            )}
            <Entry info={info} />
          </li>
        ))}
        {catalog.nodes.length > 0 && !found.length && <li className="p-2 text-soft">{t('node.none')}</li>}
      </ul>
    </>
  )
}

function Entry({ info }: { info: NodeInfo }) {
  const type = info.outputs[0]?.type ?? 'File'
  const Icon = TYPE_ICON[type]
  return (
    <div data-about={info.id} className="group flex items-center rounded-md hover:bg-hover">
      <button
        type="button"
        draggable
        onDragStart={(event) => {
          event.dataTransfer.setData(DRAGGED, info.id)
          event.dataTransfer.effectAllowed = 'copy'
        }}
        onClick={() => addFromList(info)}
        data-tip={summaryOf(info)}
        className="flex h-7.5 min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 text-left"
      >
        <Icon size={14} aria-hidden="true" style={{ color: typeInk(type) }} className="shrink-0" />
        <span className="flex-1 truncate">{info.name}</span>
        <Plus size={14} aria-hidden="true" className="shrink-0 text-faint opacity-0 group-hover:opacity-100" />
      </button>
      <Button
        icon={CircleHelp}
        small
        look="plain"
        tabIndex={-1} // the key does the same, and so nobody has to pass every node twice
        tip={t('about')}
        aria-label={t('about.of', { name: info.name })}
        onClick={() => showAbout(info.id)}
        className="opacity-0 group-hover:opacity-100"
      />
    </div>
  )
}
