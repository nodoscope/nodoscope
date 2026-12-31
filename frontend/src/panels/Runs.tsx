import { CircleAlert, CircleCheck, CircleSlash, CircleX, Clock, Ellipsis, LoaderCircle, Square } from 'lucide-react'
import type { RunInfo } from '../api/contracts.gen'
import { type TextKey, t } from '../i18n'
import { seconds, when } from '../i18n/time'
import { openRun, showFolder } from '../store/files'
import { attempt, openDialog } from '../store/screen'
import { isOpen, stop, useStatus } from '../store/status'
import { Button } from '../ui/Button'
import { type MenuEntry, menuBelow } from '../ui/Menu'

type RunLook = { icon: typeof Clock; colour: string; text: TextKey; short?: TextKey }

const LOOK: Record<RunInfo['state'], RunLook> = {
  queued: { icon: Clock, colour: 'text-faint', text: 'runs.queued', short: 'runs.queued' },
  running: { icon: LoaderCircle, colour: 'text-run animate-spin', text: 'runs.running', short: 'runs.running' },
  done: { icon: CircleCheck, colour: 'text-good', text: 'runs.done' },
  failed: { icon: CircleX, colour: 'text-bad', text: 'runs.failed', short: 'runs.failed.short' },
  incomplete: { icon: CircleAlert, colour: 'text-stale', text: 'runs.incomplete', short: 'runs.incomplete.short' },
  stopped: { icon: CircleSlash, colour: 'text-faint', text: 'runs.stopped', short: 'runs.stopped' },
}

/** The queue and the history, newest first. */
export function Runs() {
  const runs = useStatus((status) => status.runs).filter((info) => !info.quiet)
  if (!runs.length) return <p className="p-4 text-soft">{t('runs.none')}</p>
  return (
    <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto p-2">
      {runs.map((info) => (
        <Entry key={info.id} info={info} />
      ))}
    </ul>
  )
}

function Entry({ info }: { info: RunInfo }) {
  const { icon: Icon, colour, text, short } = LOOK[info.state]
  const about = [
    when(info.created),
    info.seconds !== null && seconds(info.seconds),
    short && t(short),
    info.only && t('runs.only', { items: info.only.join(', ') }),
  ].filter(Boolean)
  const more = (button: Element) => {
    const { saved } = info
    const complete = info.state === 'done' || info.state === 'failed'
    const entries: MenuEntry[] = [
      { label: t('runs.open'), pick: () => void openRun(info.id) },
      { label: t('results.save'), disabled: !complete, pick: () => openDialog({ name: 'results', of: info }) },
      ...(saved ? [{ label: t('results.show'), pick: () => void showFolder(saved) }] : []),
    ]
    menuBelow(button, entries, t('runs.more'))
  }
  return (
    <li className="group flex items-center gap-2 rounded-md py-1.5 pr-1 pl-2 hover:bg-hover">
      <span role="img" aria-label={t(text)} data-tip={info.message || t(text)} className="shrink-0">
        <Icon size={15} aria-hidden="true" className={colour} />
      </span>
      <button
        type="button"
        className="min-w-0 flex-1 text-left"
        data-tip={t('runs.open')}
        onClick={() => void openRun(info.id)}
      >
        <span className="block truncate">{info.name || t('file.unnamed')}</span>
        <span className="block truncate text-2xs text-faint">{about.join(' · ')}</span>
      </button>
      {isOpen(info) ? (
        <Button
          icon={Square}
          small
          look="plain"
          tip={t('run.stop')}
          onClick={() => void attempt(() => stop(info.id))}
        />
      ) : (
        <Button
          icon={Ellipsis}
          small
          look="plain"
          tip={t('runs.more')}
          onClick={(event) => more(event.currentTarget)}
        />
      )}
    </li>
  )
}
