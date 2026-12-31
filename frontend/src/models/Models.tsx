import { CircleCheck, CloudDownload, LoaderCircle, type LucideIcon, Plus, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { explain, type Refused } from '../api/ask'
import type { ModelInfo, ModelTask } from '../api/contracts.gen'
import { inputOf } from '../graph/catalog'
import { stepOf } from '../graph/types'
import { t } from '../i18n'
import { size } from '../i18n/time'
import { setParam } from '../store/actions'
import { useFlow } from '../store/flow'
import { useInfo } from '../store/library'
import { cardFor, getModel, loadModels, removeModel, useModels } from '../store/models'
import { attempt, openDialog } from '../store/screen'
import { openWizard } from '../store/wizard'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { About } from './About'

const close = () => openDialog(null)

const LOOK: Record<ModelInfo['state'], { icon: LucideIcon; colour: string }> = {
  here: { icon: CircleCheck, colour: 'text-good' },
  missing: { icon: CloudDownload, colour: 'text-faint' },
  loading: { icon: LoaderCircle, colour: 'text-run animate-spin' },
  failed: { icon: TriangleAlert, colour: 'text-bad' },
}

const isMissing = ({ state }: ModelInfo): boolean => state === 'missing' || state === 'failed'

/** Which model a node uses. Without a node: which there are. */
export function Models({ node = '', port = '', chosen = '' }: { node?: string; port?: string; chosen?: string }) {
  const step = useFlow((flow) => stepOf(flow.graph, node))
  const input = inputOf(useInfo(step?.data.type ?? ''), port)
  const models = useList(input?.models)
  const [picked, setPicked] = useState(chosen || String(step?.data.params[port] ?? ''))
  const model = models.find(({ card }) => card.id === picked) ?? models[0]
  const to = input ? { node, port } : null

  useEffect(() => void attempt(loadModels), []) // another program may have added one, or taken the memory

  const use = (one: ModelInfo) => {
    if (isMissing(one)) {
      if (!one.card.file.url) {
        openWizard({ wanted: one.card, to })
        return
      }
      void getModel(one.card)
    }
    if (!to) return
    setParam(node, port, one.card.id)
    close()
  }
  const label = () => {
    if (!model || !isMissing(model)) return t('models.use')
    if (!model.card.file.url) return t('model.choose.file')
    return t(to ? 'models.getUse' : 'models.get', { size: size(model.card.file.bytes) })
  }
  return (
    <Dialog
      title={t(to ? 'model.choose' : 'models')}
      size="w-[58rem]"
      onClose={close}
      footer={
        <>
          <Button icon={Plus} className="mr-auto" onClick={() => openWizard({ to })}>
            {t('models.add')}
          </Button>
          <Button onClick={close}>{t(to ? 'cancel' : 'close')}</Button>
          {model && (to || isMissing(model)) && (
            <Button look="main" onClick={() => use(model)}>
              {label()}
            </Button>
          )}
        </>
      }
    >
      <div className="flex h-[min(58vh,32rem)] gap-5">
        <ul aria-label={t('models')} className="w-60 shrink-0 space-y-0.5 overflow-y-auto border-line border-r pr-3">
          {models.map((each) => (
            <li key={each.card.id}>
              <Row
                model={each}
                shown={each === model}
                onClick={() => setPicked(each.card.id)}
                onDoubleClick={() => to && use(each)}
              />
            </li>
          ))}
          {!models.length && <li className="p-1 text-soft">{t('models.none')}</li>}
        </ul>
        {model && (
          <section aria-label={model.card.name} className="min-w-0 flex-1 space-y-3 overflow-y-auto">
            <h3 className="font-semibold text-base">{model.card.name}</h3>
            {model.state === 'failed' && <Box look="bad" text={model.message} />}
            <About card={model.card} fits={model.fits} />
            <Manage key={model.card.id} model={model} />
          </section>
        )}
      </div>
    </Dialog>
  )
}

/** Those for these tasks, also what the workflow on the screen brings along and this computer doesn't have. */
function useList(tasks: ModelTask[] | undefined): ModelInfo[] {
  const saved = useFlow((flow) => flow.graph.requires.models)
  const all = useModels((models) => models.all)
  const strangers = Object.entries(saved ?? {}).flatMap(([id, mine]): ModelInfo[] => {
    const card = cardFor(id, mine, all)
    if (!card || all?.[id]?.card === card) return []
    return [{ card, own: false, state: 'missing', done: 0, message: '', fits: null }]
  })
  const names = new Set(strangers.map(({ card }) => card.id))
  const here = Object.values(all ?? {}).filter(({ card }) => !names.has(card.id))
  return [...here, ...strangers].filter(({ card }) => !tasks || tasks.includes(card.task))
}

type RowProps = { model: ModelInfo; shown: boolean; onClick: () => void; onDoubleClick: () => void }

function Row({ model, shown, onClick, onDoubleClick }: RowProps) {
  const { card, own, state, done } = model
  const { icon: Icon, colour } = LOOK[state]
  const { bytes, url } = card.file
  const text = {
    here: t(own ? 'models.own' : 'models.here'),
    missing: url ? t('models.missing', { size: size(bytes) }) : t('models.lost'),
    loading: t('load.loading', { done: size(done), bytes: size(bytes) }),
    failed: t('models.failed'),
  }[state]
  return (
    <button
      type="button"
      aria-pressed={shown}
      data-first={shown || undefined}
      onClick={onClick}
      onDoubleClick={onDoubleClick}
      className={`flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-hover ${shown ? 'bg-brand/15 hover:bg-brand/20' : ''}`}
    >
      <Icon size={15} aria-hidden="true" className={`mt-0.5 shrink-0 ${colour}`} />
      <span className="min-w-0">
        <span className="block truncate font-medium">{card.name}</span>
        <span className="block text-soft text-xs">{text}</span>
      </span>
    </button>
  )
}

/** Its file takes room, and what the user has written about their own model can be wrong. */
function Manage({ model: { card, own, state } }: { model: ModelInfo }) {
  const [sure, setSure] = useState(false)
  const [trouble, setTrouble] = useState<Refused | null>(null)
  if (state !== 'here') return null
  const remove = () => {
    setTrouble(null)
    removeModel(card.id).catch((problem) => setTrouble(explain(problem)))
  }
  return (
    <>
      {trouble && (
        <div role="alert">
          <Box look="bad" text={trouble.message} hint={trouble.hint} />
        </div>
      )}
      {sure && (
        <Box look="warn" text={t('models.remove.sure', { name: card.name })} hint={t('models.remove.about')}>
          <div className="mt-2 flex gap-2">
            <Button small onClick={remove}>
              {t('models.remove')}
            </Button>
            <Button small onClick={() => setSure(false)}>
              {t('models.keep')}
            </Button>
          </div>
        </Box>
      )}
      {!sure && (
        <div className="flex gap-2">
          {own && (
            <Button small onClick={() => openWizard({ again: card })}>
              {t('models.describe')}
            </Button>
          )}
          {/* The file of one that comes with Nodoscope can be downloaded again. */}
          <Button small onClick={own ? () => setSure(true) : remove}>
            {t(own ? 'models.remove' : 'models.remove.file')}
          </Button>
        </div>
      )}
    </>
  )
}
