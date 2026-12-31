import { Clock, Folder, HardDrive, House, Images, type LucideIcon, MonitorUp, Star } from 'lucide-react'
import { type ReactNode, useEffect, useState } from 'react'
import { ask, explain, type Refused } from '../api/ask'
import type { FileEntry, FolderView, Place } from '../api/contracts.gen'
import { count, t } from '../i18n'
import { size, when } from '../i18n/time'
import { useFlow } from '../store/flow'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { adviceFor } from './unreadable'

// Folders of this computer. A browser doesn't tell a page where a file is, so its own dialog is of no use here.

const PLACE_ICON: Record<Place['kind'], LucideIcon> = {
  home: House,
  folder: Folder,
  drive: HardDrive,
  sample: Star,
  recent: Clock,
}

const LAST = 'nodoscope.folder.'

/** Where people have such files */
const USUAL: Record<string, string> = { images: 'Pictures', models: 'Downloads' }

/** The folder that is open. `purpose` keeps images, workflows and results apart, because they are in different places. */
export function useFolder(purpose: string, endings: string[]) {
  const [view, setView] = useState<FolderView | null>(null)
  const [trouble, setTrouble] = useState<Refused | null>(null)
  const [busy, setBusy] = useState(false)
  const wanted = endings.join(',')

  /** `named`: the user has typed the path. That allows Nodoscope to ask the computer that it is on. */
  const go = async (folder: string, named = false) => {
    setBusy(true)
    try {
      const found = await ask<FolderView>('/api/files', { query: { folder, endings: wanted, named } })
      setView(found)
      setTrouble(null)
      localStorage.setItem(LAST + purpose, found.path)
      return true
    } catch (problem) {
      setTrouble(explain(problem))
      return false
    } finally {
      setBusy(false)
    }
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: begins once, and again only for other kinds of files
  useEffect(() => {
    const begin = async () => {
      const last = localStorage.getItem(LAST + purpose) ?? useFlow.getState().folder
      if (last && (await go(last))) return
      const places = await ask<Place[]>('/api/places').catch((problem) => {
        setTrouble(explain(problem))
        return []
      })
      const [first] = places
      // Whoever starts Nodoscope in a folder wants to work there, unless it is just where a terminal begins.
      const usual = USUAL[purpose] ?? (first?.kind === 'home' ? 'Documents' : null)
      const best = places.find((place) => place.name === usual) ?? first
      if (best) await go(best.path)
    }
    void begin()
  }, [purpose, wanted])

  return { view, trouble, busy, go }
}

type Open = ReturnType<typeof useFolder>

/** Places on the left, and what is in the folder on the right. Nobody saves something among the samples. */
export function Browser({
  folder,
  samples = true,
  hint,
  children,
}: {
  folder: Open
  samples?: boolean
  hint?: string
  children: ReactNode
}) {
  const { view, trouble, go } = folder
  const [places, setPlaces] = useState<Place[]>([])
  useEffect(() => {
    ask<Place[]>('/api/places').then(setPlaces, () => {})
  }, [])
  return (
    <div className="flex h-[min(56vh,34rem)] gap-3">
      <div className="flex w-44 shrink-0 flex-col border-line border-r pr-2">
        <nav aria-label={t('files.places')} className="min-h-0 flex-1 overflow-y-auto">
          {places.map(({ name, path, kind }) => {
            if (kind === 'sample' && !samples) return null
            const Icon = name === 'Pictures' ? Images : name === 'Desktop' ? MonitorUp : PLACE_ICON[kind]
            return (
              <button
                key={path}
                type="button"
                data-tip={path}
                aria-current={view?.path === path}
                onClick={() => void go(path)}
                className={`flex h-7.5 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-hover ${view?.path === path ? 'bg-hover font-medium' : ''}`}
              >
                <Icon size={14} aria-hidden="true" className="shrink-0 text-faint" />
                <span className="truncate">{name}</span>
              </button>
            )
          })}
        </nav>
        {hint && <p className="px-2 pt-2 text-faint">{hint}</p>}
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <Path view={view} go={go} />
        {trouble && (
          <div role="alert">
            <Box look="bad" className="mt-2" text={trouble.message} hint={trouble.hint} />
          </div>
        )}
        <div className="mt-2 min-h-0 flex-1 overflow-y-auto">{view && children}</div>
      </div>
    </div>
  )
}

/** Where the folder is. A path can also be typed or pasted, for example to a shared drive. */
function Path({ view, go }: { view: FolderView | null; go: Open['go'] }) {
  const [typed, setTyped] = useState<string | null>(null)
  if (typed !== null || !view) {
    return (
      <input
        type="text"
        aria-label={t('files.path')}
        // biome-ignore lint/a11y/noAutofocus: the user has just asked to type here
        autoFocus={typed !== null}
        value={typed ?? ''}
        spellCheck={false}
        onFocus={(event) => event.target.select()}
        onChange={(event) => setTyped(event.target.value)}
        onBlur={() => setTyped(null)}
        onKeyDown={async (event) => {
          if (event.key === 'Enter' && typed && (await go(typed.trim().replace(/^"|"$/g, ''), true))) setTyped(null)
          if (event.key !== 'Escape') return
          event.preventDefault() // it would close the dialog
          setTyped(null)
        }}
        className="field h-7.5!"
      />
    )
  }
  const parts = [...view.parents, { name: view.name, path: view.path }]
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: the button at its end does the same
    // biome-ignore lint/a11y/useKeyWithClickEvents: same
    <div
      className="flex h-7.5 items-center rounded-md bg-field px-1"
      onClick={(event) => event.target === event.currentTarget && setTyped(view.path)}
    >
      {/* Backwards, so that the beginning is cut off if the path is too long, and not the end. */}
      <span className="flex min-w-0 flex-1 flex-row-reverse overflow-hidden">
        {[...parts].reverse().map(({ name, path }, index) => (
          <span key={path} className="flex shrink-0 items-center first:mr-auto">
            {index < parts.length - 1 && <span className="text-faint">/</span>}
            <button type="button" className="rounded px-1.5 py-0.5 hover:bg-hover" onClick={() => void go(path)}>
              {name}
            </button>
          </span>
        ))}
      </span>
      <Button small look="plain" onClick={() => setTyped(view.path)}>
        {t('files.type')}
      </Button>
    </div>
  )
}

export function Folders({ view, go }: { view: FolderView; go: Open['go'] }) {
  return view.folders.map(({ name, path }) => (
    <button
      key={path}
      type="button"
      onClick={() => void go(path)}
      className="flex h-7.5 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-hover"
    >
      <Folder size={15} aria-hidden="true" className="shrink-0 text-faint" />
      <span className="truncate">{name}</span>
    </button>
  ))
}

type FileRowProps = {
  file: FileEntry
  picture?: boolean
  chosen?: boolean
  onClick: (event: React.MouseEvent) => void
  onDoubleClick?: () => void
}

export function FileRow({ file, picture, chosen, onClick, onDoubleClick }: FileRowProps) {
  return (
    <button
      type="button"
      aria-pressed={chosen}
      onClick={onClick}
      onDoubleClick={onDoubleClick}
      className={`flex w-full items-center gap-2 rounded-md px-2 text-left hover:bg-hover ${picture ? 'h-10' : 'h-7.5'} ${chosen ? 'bg-brand/15 hover:bg-brand/20' : ''}`}
    >
      {picture && (
        <img
          src={pictureOf(file)}
          alt=""
          loading="lazy"
          onError={(event) => event.currentTarget.classList.add('invisible')}
          className="size-8 shrink-0 rounded bg-field object-contain"
        />
      )}
      <span className="min-w-0 flex-1 truncate">{file.name}</span>
      <span className="shrink-0 text-faint text-xs">{when(1000 * file.changed)}</span>
      <span className="w-14 shrink-0 text-right text-faint text-xs tabular-nums">{size(file.bytes)}</span>
    </button>
  )
}

const pictureOf = ({ path, changed }: FileEntry): string =>
  `/api/files/picture?${new URLSearchParams({ path, size: '64', v: String(changed) })}`

/** What isn't in the list, so that nobody wonders where a file is. `images`: these are what the user looks for. */
export function Others({ view, kinds, images = false }: { view: FolderView; kinds: string; images?: boolean }) {
  const { files, folders, more, others } = view
  const numbers = Object.values(others)
  const left = numbers.reduce((sum, n) => sum + n, 0)
  const nothing = !left && !files.length && !folders.length
  // Raw photos lie beside those that can be used. Only whoever has nothing else needs to know what to do with them.
  const advice = images && Math.max(0, ...numbers) > files.length ? adviceFor(Object.keys(others)) : null
  if (!more && !left && !nothing) return null
  return (
    <div className="space-y-2 p-2 text-faint">
      {more > 0 && <p>{count('files.more', more)}</p>}
      {left > 0 && <p>{count('files.others', left, { kinds })}</p>}
      {nothing && <p>{t('files.nothing', { kinds })}</p>}
      {advice && <Box look="warn" className="text-ink" text={advice} />}
    </div>
  )
}
