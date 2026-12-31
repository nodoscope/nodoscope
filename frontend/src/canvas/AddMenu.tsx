import { Search } from 'lucide-react'
import { type KeyboardEvent, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { NodeInfo } from '../api/contracts.gen'
import { summaryOf } from '../graph/catalog'
import { matching } from '../graph/connect'
import { search } from '../graph/search'
import { t } from '../i18n'
import { Help } from '../panels/AboutNode'
import { addFromSearch, selection } from '../store/actions'
import { useLibrary } from '../store/library'
import { type Adding, useScreen } from '../store/screen'
import { TYPE_ICON, typeInk } from '../ui/icons'
import { focusNode } from './view'

const SIZE = { width: 560, height: 380 }

export function AddMenu() {
  const adding = useScreen((screen) => screen.adding)
  return adding && <AddBox key={`${adding.at.x} ${adding.at.y}`} adding={adding} />
}

/** Search for a node and put it where the pointer was. With a loose wire, only nodes that fit are listed. */
function AddBox({ adding }: { adding: Adding }) {
  const [query, setQuery] = useState('')
  const [at, setAt] = useState(0)
  const [early, setEarly] = useState(false) // Enter was pressed before the list of nodes was there
  const { catalog, ready } = useLibrary()
  const box = useRef<HTMLDivElement>(null)
  const text = useRef<HTMLDivElement>(null)
  const [before] = useState(document.activeElement)
  const { end } = adding

  const found = useMemo(() => {
    const fitting = end ? catalog.nodes.filter((info) => matching(catalog, info, end.type, end.side)) : catalog.nodes
    return search(fitting, query)
  }, [catalog, end, query])
  const chosen = found[Math.min(at, found.length - 1)]

  const close = () => useScreen.setState({ adding: null })
  const take = (info: NodeInfo | undefined) => {
    if (!info) return
    close()
    addFromSearch(info, adding)
    const [added] = selection()
    if (added) focusNode(added)
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: only at the moment when the list arrives
  useEffect(() => {
    if (!early || !ready) return
    setEarly(false)
    take(chosen)
  }, [early, ready])

  useEffect(() => {
    const outside = (event: Event) => {
      if (!box.current?.contains(event.target as Element)) useScreen.setState({ adding: null })
    }
    document.addEventListener('pointerdown', outside, true)
    return () => {
      document.removeEventListener('pointerdown', outside, true)
      const lost = !document.activeElement || document.activeElement === document.body
      if (lost && before instanceof HTMLElement) before.focus({ preventScroll: true })
    }
  }, [before])

  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    const width = Math.min(SIZE.width, innerWidth - 16)
    element.style.left = `${Math.max(8, Math.min(adding.at.x - 20, innerWidth - width - 8))}px`
    element.style.top = `${Math.max(8, Math.min(adding.at.y - 20, innerHeight - SIZE.height - 8))}px`
  }, [adding])

  useEffect(() => {
    box.current?.querySelector(`[data-index="${at}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [at])

  /** The focus stays in the field, so its keys move what is beside the list. */
  const read = (step: 1 | -1) => text.current?.scrollBy({ top: step * 0.8 * text.current.clientHeight })

  function press(event: KeyboardEvent) {
    if (event.key === 'ArrowDown') setAt(Math.min(at + 1, found.length - 1))
    else if (event.key === 'ArrowUp') setAt(Math.max(at - 1, 0))
    else if (event.key === 'PageDown') read(1)
    else if (event.key === 'PageUp') read(-1)
    else if (event.key === 'Enter') ready ? take(chosen) : setEarly(true)
    else if (event.key === 'Escape') close()
    else return
    event.preventDefault()
  }

  return (
    <div
      ref={box}
      role="dialog"
      aria-label={t('node.add')}
      className="fixed z-30 flex max-w-[calc(100vw-16px)] flex-col overflow-hidden rounded-xl border border-line bg-panel shadow-pop"
      style={{ width: SIZE.width, height: SIZE.height }}
    >
      <div className="flex items-center gap-2 border-line border-b px-3">
        <Search size={16} className="text-faint" aria-hidden="true" />
        <input
          // biome-ignore lint/a11y/noAutofocus: the user opened this to type
          autoFocus
          type="text"
          role="combobox"
          aria-expanded="true"
          aria-controls="found-nodes"
          aria-activedescendant={chosen && `found-${chosen.id}`}
          aria-label={t('node.search')}
          placeholder={end ? t('node.searchFor', { type: end.type }) : t('node.search')}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value)
            setAt(0)
            setEarly(false)
          }}
          onKeyDown={press}
          className="h-10 flex-1 bg-transparent outline-none placeholder:text-faint"
        />
      </div>
      <div className="flex min-h-0 flex-1">
        <div id="found-nodes" role="listbox" aria-label={t('node.add')} className="w-60 shrink-0 overflow-y-auto p-1">
          {found.map((info, index) => (
            <div key={info.id}>
              {!query && info.category !== found[index - 1]?.category && (
                <p className="px-2 pt-2 pb-1 text-2xs text-faint uppercase tracking-wide">{info.category}</p>
              )}
              {/* biome-ignore lint/a11y/useKeyWithClickEvents: the arrow keys and Enter work in the field above */}
              {/* biome-ignore lint/a11y/useFocusableInteractive: the focus stays in the field above */}
              <div
                id={`found-${info.id}`}
                role="option"
                aria-selected={info === chosen}
                data-index={index}
                onPointerMove={() => setAt(index)}
                onClick={() => take(info)}
                className={`cursor-pointer rounded-md px-2 py-1.5 ${info === chosen ? 'bg-hover' : ''}`}
              >
                {info.name}
              </div>
            </div>
          ))}
          {!found.length && <p className="p-3 text-soft">{t(ready ? 'node.none' : 'node.soon')}</p>}
        </div>
        {chosen && (
          <div key={chosen.id} ref={text} className="min-w-0 flex-1 overflow-y-auto border-line border-l p-3">
            <About info={chosen} />
          </div>
        )}
      </div>
    </div>
  )
}

/** What a node does, what it needs and what it gives. Whoever wants to know more reads on below that. */
function About({ info }: { info: NodeInfo }) {
  return (
    <>
      <h2 className="font-semibold">{info.name}</h2>
      <p className="mt-1 text-soft">{summaryOf(info)}</p>
      <PortList title={t('node.needs')} ports={info.inputs} />
      <PortList title={t('node.gives')} ports={info.outputs} />
      <div className="mt-3 space-y-2 border-line border-t pt-3 text-soft empty:hidden">
        <Help info={info} rest />
      </div>
    </>
  )
}

function PortList({ title, ports }: { title: string; ports: (NodeInfo['inputs'][0] | NodeInfo['outputs'][0])[] }) {
  if (!ports.length) return null
  return (
    <>
      <h3 className="mt-3 text-2xs text-faint uppercase tracking-wide">{title}</h3>
      <ul className="mt-1 space-y-1">
        {ports.map((port) => {
          const Icon = TYPE_ICON[port.type]
          return (
            <li key={port.name} className="flex items-center gap-1.5">
              <Icon size={13} aria-hidden="true" style={{ color: typeInk(port.type) }} />
              {port.label}
              {'optional' in port && port.optional && <span className="text-faint">{t('port.optional')}</span>}
            </li>
          )
        })}
      </ul>
    </>
  )
}
