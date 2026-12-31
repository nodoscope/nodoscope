import { BrainCircuit, CloudDownload, Cog, Images, type LucideIcon, Network, RefreshCw, Unplug, X } from 'lucide-react'
import { type ReactNode, useEffect } from 'react'
import { ask } from '../api/ask'
import type { ProgramName, SampleInfo } from '../api/contracts.gen'
import { ownFiles } from '../graph/files'
import { t } from '../i18n'
import { size } from '../i18n/time'
import { siteOf } from '../models/card'
import { openOwnVersion } from '../store/files'
import { useFlow } from '../store/flow'
import { useLibrary } from '../store/library'
import { getModel, useCard, useModels } from '../store/models'
import { lookAtProgram, startProgram, usePrograms } from '../store/programs'
import { attempt } from '../store/screen'
import { check, useStatus } from '../store/status'
import { openWizard } from '../store/wizard'
import { Button } from '../ui/Button'

/** What the user should know before anything else works. */
export function Banners() {
  const line = useStatus((status) => status.line)
  const updated = useStatus((status) => status.updated)
  const samples = useStatus((status) => status.check?.samples)
  const models = useStatus((status) => status.check?.models)
  const programs = useStatus((status) => status.check?.programs)
  const computers = useStatus((status) => status.check?.computers)
  return (
    <div className="pointer-events-none absolute inset-x-0 top-3 z-20 flex flex-col items-center gap-2 px-3">
      {line === 'lost' && <Banner icon={Unplug} text={t('offline.message')} hint={t('offline.hint')} />}
      {line === 'locked' && <Banner icon={Unplug} text={t('locked.message')} hint={t('locked.hint')} />}
      {updated && (
        <Banner icon={RefreshCw} text={t('updated.message')} hint={t('updated.hint')}>
          <Button small onClick={() => location.reload()}>
            {t('updated.load')}
          </Button>
        </Banner>
      )}
      {computers?.map((name) => (
        <OtherComputer key={name} name={name} />
      ))}
      {samples?.map((id) => (
        <Sample key={id} id={id} />
      ))}
      {models?.map((id) => (
        <Model key={id} id={id} />
      ))}
      {programs?.map((id) => (
        <Program key={id} id={id} />
      ))}
      <OwnImages />
    </div>
  )
}

type BannerProps = { icon: LucideIcon; text: string; hint?: string; children?: ReactNode }

function Banner({ icon: Icon, text, hint, children }: BannerProps) {
  return (
    <div
      role="alert"
      className="pointer-events-auto flex max-w-2xl items-center gap-3 rounded-lg border border-stale/60 bg-panel px-3 py-2 shadow-pop"
    >
      <Icon size={18} aria-hidden="true" className="shrink-0 text-stale" />
      <div className="min-w-0">
        <p className="font-medium">{text}</p>
        {hint && <p className="text-soft">{hint}</p>}
      </div>
      {children}
    </div>
  )
}

/** What suits the sample images rarely suits others, and nobody would know what to change. */
function OwnImages() {
  const catalog = useLibrary((library) => library.catalog)
  const wrong = useFlow(({ template, graph }) => template !== null && ownFiles(catalog, graph).length > 0)
  if (!wrong) return null
  return (
    <Banner icon={Images} text={t('own.message')} hint={t('own.hint')}>
      <Button small look="main" className="shrink-0" onClick={() => void openOwnVersion()}>
        {t('own.open')}
      </Button>
      <Button icon={X} small look="plain" tip={t('close')} onClick={() => useFlow.setState({ template: null })} />
    </Banner>
  )
}

/** The workflow of a stranger can name any computer. On Windows, the first question already introduces the user there. */
function OtherComputer({ name }: { name: string }) {
  const allow = () =>
    attempt(async () => {
      await ask(`/api/computers/${encodeURIComponent(name)}`, { method: 'PUT' })
      await check()
    })
  return (
    <Banner icon={Network} text={t('computer.message', { name })} hint={t('computer.hint')}>
      <Button small className="shrink-0" onClick={() => void allow()}>
        {t('computer.allow')}
      </Button>
    </Banner>
  )
}

type DownloadProps = { state: SampleInfo['state']; done: number; bytes: number; end: string; get: () => void }

/** The button that starts it, or how far it is. `end`: what happens when everything is there. */
function Download({ state, done, bytes, end, get }: DownloadProps) {
  if (state !== 'loading') {
    return (
      <Button small look="main" className="shrink-0" onClick={get}>
        {t(state === 'failed' ? 'load.again' : 'load.get')}
      </Button>
    )
  }
  return <Loading done={done} bytes={bytes} end={end} />
}

/** Not live, although the banner is. Otherwise a screen reader would read all of it aloud several times a second. */
function Loading({ done, bytes, end }: Pick<DownloadProps, 'done' | 'bytes' | 'end'>) {
  return (
    <span aria-live="off" className="w-28 shrink-0 text-right text-soft tabular-nums">
      {done < bytes ? t('load.loading', { done: size(done), bytes: size(bytes) }) : end}
      <progress max={bytes} value={done} aria-hidden="true" className="block h-1 w-full" />
    </span>
  )
}

const keep = (found: SampleInfo) =>
  useStatus.setState(({ samples }) => ({ samples: { ...samples, [found.id]: found } }))

/** Sample data is downloaded only when somebody asks for it. */
function Sample({ id }: { id: string }) {
  const sample = useStatus((status) => status.samples[id])
  useEffect(() => {
    if (!sample) void attempt(async () => (await ask<SampleInfo[]>('/api/samples')).forEach(keep))
  }, [sample])
  if (!sample) return null
  const { title, licence, bytes, message } = sample
  const get = () => attempt(async () => keep(await ask<SampleInfo>(`/api/samples/${id}`, { method: 'POST' })))
  const hint = message || t('sample.about', { title, size: size(bytes), licence })
  return (
    <Banner icon={CloudDownload} text={t('sample.missing')} hint={hint}>
      <Download {...sample} end={t('sample.unpacking')} get={() => void get()} />
    </Banner>
  )
}

/** So are models. The workflow of a stranger can name any place on the web, so the user sees which one it is. */
function Model({ id }: { id: string }) {
  const card = useCard(id)
  const known = useModels((models) => models.all?.[id])
  if (!card) return null
  const { name, licence, file } = card
  const { bytes, url } = file
  const text = t('model.missing', { name })
  if (!url) {
    return (
      <Banner icon={BrainCircuit} text={text} hint={t('model.ask', { file: file.name ?? '' })}>
        <Button small look="main" className="shrink-0" onClick={() => openWizard({ wanted: card })}>
          {t('model.choose.file')}
        </Button>
      </Banner>
    )
  }
  const { state = 'missing', done = 0, message = '' } = known?.card.file.sha256 === file.sha256 ? known : {}
  const about = t('model.from', { size: size(bytes), site: siteOf(url), licence: licence || t('card.licence.none') })
  return (
    <Banner icon={BrainCircuit} text={text} hint={message || about}>
      <Download state={state} done={done} bytes={bytes} end={t('load.checking')} get={() => void getModel(card)} />
    </Banner>
  )
}

/** Programs of their own that some nodes need. They are installed or started only after somebody has asked for it. */
function Program({ id }: { id: ProgramName }) {
  const program = usePrograms((programs) => programs[id])
  const ended = useStatus((status) => status.run?.ended)
  // biome-ignore lint/correctness/useExhaustiveDependencies: a run finds out if the program isn't there any more
  useEffect(() => {
    const look = () => void lookAtProgram(id)
    look()
    window.addEventListener('focus', look) // back from another window, where the user may have started it
    return () => window.removeEventListener('focus', look)
  }, [id, ended])
  if (!program || program.state === 'here') return null
  const { title, licence, bytes, done, state, step, message, get, startable, installs } = program
  if (state === 'loading') {
    const text = t(installs ? 'program.installing' : 'program.starting', { title })
    return (
      <Banner icon={Cog} text={text} hint={t(`program.step.${step ?? (installs ? 'download' : 'docker')}`)}>
        {step === 'download' && <Loading done={done} bytes={bytes} end="" />}
      </Banner>
    )
  }
  const text = t(installs ? 'program.absent' : 'program.missing', { title })
  const about = installs ? 'program.offer' : get ? 'program.docker' : 'program.about'
  return (
    <Banner icon={Cog} text={text} hint={message || t(about, { size: size(bytes), licence })}>
      {get ? (
        <a href={get} target="_blank" rel="noreferrer" className="button main small shrink-0">
          {t('program.get')}
        </a>
      ) : (
        startable && (
          <Button small look="main" className="shrink-0" onClick={() => void startProgram(id)}>
            {t(state === 'failed' ? 'load.again' : installs ? 'program.install' : 'program.start')}
          </Button>
        )
      )}
    </Banner>
  )
}
