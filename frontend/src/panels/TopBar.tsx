import { ChevronDown, FileText, PanelRight, Play, Square, Target, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import type { NodeChanged } from '../api/contracts.gen'
import { keysOf } from '../canvas/keys'
import { isStep } from '../graph/types'
import { count, t } from '../i18n'
import { goTo, selection, start, stopRun, tryItem } from '../store/actions'
import { useDoing } from '../store/doing'
import { isChanged, newFlow, openPath, recentFiles, save } from '../store/files'
import { useFlow } from '../store/flow'
import { useTitle } from '../store/library'
import { openDialog, type Theme, toggleViewer, useScreen } from '../store/screen'
import { isOpen, useStatus } from '../store/status'
import { Button } from '../ui/Button'
import { isIdle } from '../ui/icons'
import { type MenuEntry, menuBelow } from '../ui/Menu'

export function TopBar() {
  return (
    <header
      data-part="top"
      className="relative flex h-12 shrink-0 items-center gap-2 border-line border-b bg-panel px-2"
    >
      <h1 className="sr-only">{t('app.name')}</h1>
      <FileMenu />
      <Name />
      <span className="flex-1" />
      <Problems />
      <Working />
      <RunButtons />
      <ViewerButton />
    </header>
  )
}

function FileMenu() {
  const open = (button: Element) => {
    const recent = recentFiles().slice(0, 6)
    const entries: MenuEntry[] = [
      { label: t('file.new'), pick: newFlow },
      { label: t('file.templates'), pick: () => openDialog({ name: 'start' }) },
      { label: t('file.open'), keys: keysOf('open'), pick: () => openDialog({ name: 'open' }) },
      ...(recent.length ? (['line'] as const) : []),
      ...recent.map(({ path, name }) => ({
        label: name || (path.split(/[\\/]/).at(-1) ?? path),
        icon: FileText,
        pick: () => void openPath(path),
      })),
      'line',
      { label: t('file.save'), keys: keysOf('save'), pick: () => void save() },
      { label: t('file.saveAs'), keys: keysOf('saveAs'), pick: () => openDialog({ name: 'save' }) },
      { label: t('results.save'), pick: () => openDialog({ name: 'results' }) },
      'line',
      ...theme(),
      'line',
      { label: t('assistant.menu'), pick: () => openDialog({ name: 'assistant' }) },
      { label: t('help'), keys: keysOf('help'), pick: () => openDialog({ name: 'help' }) },
    ]
    menuBelow(button, entries, t('file.menu'))
  }
  return (
    <Button look="plain" className="px-1.5!" aria-label={t('file.menu')} onClick={(event) => open(event.currentTarget)}>
      <img src={`${import.meta.env.BASE_URL}icon.svg`} alt="" className="size-6" />
      <ChevronDown size={14} aria-hidden="true" className="text-faint" />
    </Button>
  )
}

const theme = (): MenuEntry[] =>
  (['system', 'light', 'dark'] satisfies Theme[]).map((name) => ({
    label: t(`theme.${name}`),
    checked: useScreen.getState().theme === name,
    pick: () => useScreen.setState({ theme: name }),
  }))

function Name() {
  const name = useFlow((flow) => flow.graph.name)
  const path = useFlow((flow) => flow.path)
  const changed = useFlow(() => isChanged())
  const [typed, setTyped] = useState<string | null>(null)
  const finish = () => {
    if (typed !== null && typed.trim() !== name) {
      useFlow.getState().edit((graph) => ({ ...graph, name: typed.trim() }))
    }
    setTyped(null)
  }
  const shown = typed ?? name
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <input
        aria-label={t('file.name')}
        data-tip={path ?? t('file.nowhere')}
        value={shown}
        placeholder={t('file.unnamed')}
        size={Math.min(48, Math.max(12, (shown || t('file.unnamed')).length))}
        spellCheck={false}
        onChange={(event) => setTyped(event.target.value)}
        onBlur={finish}
        onKeyDown={(event) => {
          if (event.key === 'Enter') event.currentTarget.blur()
          else if (event.key === 'Escape') setTyped(null)
        }}
        className="field field-sizing-content h-7! w-auto! min-w-0 bg-transparent! font-semibold text-sm"
      />
      {changed && (
        <span
          role="img"
          aria-label={t('file.changed')}
          data-tip={t('file.changed')}
          className="size-2 shrink-0 rounded-full bg-stale forced-color-adjust-none"
        />
      )}
    </div>
  )
}

/** Everything that keeps nodes from running, with a way there. */
function Problems() {
  const problems = useStatus((status) => status.check?.problems)
  const trouble = useStatus((status) => status.trouble)
  const errors = problems?.filter((problem) => problem.level === 'error') ?? []
  if (trouble) {
    return (
      <span className="flex min-w-0 items-center gap-1.5 text-bad" data-tip={trouble.hint || undefined}>
        <TriangleAlert size={15} aria-hidden="true" className="shrink-0" />
        <span className="truncate">{trouble.message}</span>
      </span>
    )
  }
  if (!errors.length) return null
  const open = (button: Element) => {
    const { nodes } = useFlow.getState().graph
    const entries = errors.map((problem): MenuEntry => {
      const node = nodes.filter(isStep).find((each) => each.id === problem.node)
      const { node: id } = problem
      return {
        label: node?.data.title ? `${node.data.title}: ${problem.message}` : problem.message,
        icon: TriangleAlert,
        disabled: !id,
        pick: () => id && goTo(id),
      }
    })
    menuBelow(button, entries, t('problems'))
  }
  return (
    <Button
      icon={TriangleAlert}
      look="plain"
      className="text-stale"
      tip={t('problems.tip')}
      aria-label={count('problems', errors.length)}
      onClick={(event) => open(event.currentTarget)}
    >
      {errors.length}
    </Button>
  )
}

/** What the run does now, and how far it is. */
function Working() {
  const run = useStatus((status) => status.run)
  const waiting = useStatus((status) => status.runs.filter((info) => info.state === 'queued').length)
  const lights = Object.values(run?.lights ?? {}).filter(({ state }) => !isIdle(state))
  const active = slowest(lights.filter((light) => light.state === 'running'))
  const name = useTitle(active?.node ?? null)
  const doing = useDoing(active)
  if (!run || !isOpen(run.info)) return null
  const share = lights.reduce((sum, light) => sum + light.share, 0) / (lights.length || 1)
  return (
    <>
      <span role="status" className="flex min-w-0 items-center gap-2 text-soft">
        {active && (
          <button type="button" className="truncate hover:text-ink" onClick={() => goTo(active.node)}>
            {name}{' '}
            {(active.total ?? 0) > 1 && (
              <span className="tabular-nums">{t('of', { done: active.done, total: active.total ?? 0 })}</span>
            )}
            {doing.length > 0 && <span className="ml-1.5 text-faint">{doing.join(', ')}</span>}
          </button>
        )}
        {waiting > 0 && <span className="shrink-0 text-faint">{count('run.queued', waiting)}</span>}
      </span>
      <span
        role="progressbar"
        aria-label={t('state.running')}
        aria-valuenow={Math.round(100 * share)}
        className="absolute inset-x-0 -bottom-px h-0.5"
      >
        <span className="block h-full bg-run transition-[width] duration-300" style={{ width: `${100 * share}%` }} />
      </span>
    </>
  )
}

/** The one that will need the longest. Without an estimate, the first one. */
const slowest = (lights: NodeChanged[]): NodeChanged | null =>
  lights.reduce<NodeChanged | null>((one, other) => (one && (one.left ?? 0) >= (other.left ?? 0) ? one : other), null)

function ViewerButton() {
  const open = useScreen((screen) => screen.viewer)
  return (
    <Button
      icon={PanelRight}
      look="plain"
      tip={t('panel.viewer')}
      keys={keysOf('viewer')}
      aria-pressed={open}
      onClick={toggleViewer}
    />
  )
}

function RunButtons() {
  const works = useStatus((status) => status.runs.some(isOpen))
  const empty = useFlow((flow) => !flow.graph.nodes.some(isStep))
  const item = useStatus((status) => status.item)
  const several = useStatus((status) =>
    Object.values(status.check?.lights ?? {}).some((light) => (light.total ?? 0) > 1),
  )
  const offline = useStatus((status) => status.line === 'lost' || status.line === 'locked')
  const more = (button: Element) => {
    const [only, ...others] = selection().filter((id) => !id.includes(':'))
    menuBelow(
      button,
      [
        { label: t('run'), icon: Play, keys: keysOf('run'), pick: () => void start() },
        {
          label: item ? t('run.item.named', { item }) : t('run.item'),
          icon: Target,
          keys: keysOf('try'),
          disabled: !item,
          pick: () => void tryItem(),
        },
        {
          label: t('run.to'),
          disabled: !only || others.length > 0,
          pick: () => void start({ to: only }),
        },
        'line',
        { label: t('results.save'), pick: () => openDialog({ name: 'results' }) },
      ],
      t('run.more'),
    )
  }
  return (
    <div className="flex items-center gap-1.5">
      {works && (
        <Button icon={Square} tip={t('run.stop')} keys={keysOf('stop')} onClick={() => void stopRun()}>
          {t('run.stop')}
        </Button>
      )}
      {several && (
        <Button
          icon={Target}
          tip={t('run.item.tip', { item: item ?? '' })}
          keys={keysOf('try')}
          disabled={offline || !item}
          onClick={() => void tryItem()}
        >
          {t('run.item')}
        </Button>
      )}
      <span className="flex">
        <Button
          icon={Play}
          look="main"
          className="rounded-r-none!"
          tip={t('run.tip')}
          keys={keysOf('run')}
          disabled={empty || offline}
          onClick={() => void start()}
        >
          {t('run')}
        </Button>
        <Button
          icon={ChevronDown}
          look="main"
          className="w-6! rounded-l-none! border-l-on-brand/30!"
          tip={t('run.more')}
          disabled={empty || offline}
          onClick={(event) => more(event.currentTarget)}
        />
      </span>
    </div>
  )
}
