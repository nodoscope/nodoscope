import { ArrowRight, FileText, FolderOpen, Plus, RotateCcw } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { address, ask, explain } from '../api/ask'
import type { TemplateInfo } from '../api/contracts.gen'
import { count, t } from '../i18n'
import { size, when } from '../i18n/time'
import { bringBack, newFlow, openPath, openTemplate, recentFiles, unsavedWork } from '../store/files'
import { openDialog, useScreen } from '../store/screen'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { ManualLink } from '../ui/ManualLink'

const close = () => openDialog(null)

/** The first thing a new user sees: finished workflows to try, or to use for their own images. */
export function Start() {
  const own = useScreen((screen) => screen.own)
  const [templates, setTemplates] = useState<{ samples: TemplateInfo[]; own: TemplateInfo[] } | null>(null)
  const [trouble, setTrouble] = useState('')
  const [unsaved] = useState(unsavedWork)
  const [recent] = useState(recentFiles)
  useEffect(() => {
    const load = (own: boolean) => ask<TemplateInfo[]>('/api/templates', { query: { own } })
    Promise.all([load(false), load(true)]).then(
      ([samples, own]) => setTemplates({ samples, own }),
      (problem) => setTrouble(explain(problem).message),
    )
  }, [])
  return (
    <Dialog title={t('start.title')} size="w-[56rem]" onClose={close}>
      <p className="max-w-prose text-soft">{t('start.about')}</p>
      <div className="mt-4 grid grid-cols-[1fr_15rem] gap-6 max-[700px]:grid-cols-1">
        <section>
          <h3 className="mb-2 font-semibold">{t('file.templates.short')}</h3>
          <Images own={own} />
          {trouble && <p className="text-bad">{trouble}</p>}
          <div className="grid gap-2">
            {templates?.[own ? 'own' : 'samples'].map((template) => (
              <Card key={template.id} template={template} own={own} open={() => void openTemplate(template.id, own)} />
            ))}
          </div>
        </section>
        <section className="space-y-1">
          <h3 className="mb-2 font-semibold">{t('start.own')}</h3>
          <Button icon={Plus} className="w-full justify-start!" onClick={newFlow}>
            {t('start.empty')}
          </Button>
          <Button icon={FolderOpen} className="w-full justify-start!" onClick={() => openDialog({ name: 'open' })}>
            {t('file.open')}
          </Button>
          {unsaved && (
            <Button icon={RotateCcw} className="w-full justify-start!" tip={when(unsaved.at)} onClick={bringBack}>
              <span className="truncate">
                {t('start.unsaved', { name: unsaved.workflow.name || t('file.unnamed') })}
              </span>
            </Button>
          )}
          {recent.length > 0 && <h3 className="pt-4 pb-1 font-semibold">{t('start.recent')}</h3>}
          {recent.map(({ path, name }) => (
            <button
              key={path}
              type="button"
              data-tip={path}
              onClick={() => void openPath(path)}
              className="flex h-7.5 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-hover"
            >
              <FileText size={14} aria-hidden="true" className="shrink-0 text-faint" />
              <span className="truncate">{name || path.split(/[\\/]/).at(-1)}</span>
            </button>
          ))}
        </section>
      </div>
    </Dialog>
  )
}

/** Every template exists twice: ready to try, and with a guide for the user's own images. */
function Images({ own }: { own: boolean }) {
  const name = useId()
  const choice = (value: boolean, text: string) => (
    <label className="flex-1 cursor-pointer rounded-md px-3 py-1.5 text-center font-medium text-soft has-focus-visible:outline-2 has-focus-visible:outline-brand has-checked:bg-card has-checked:text-ink has-checked:shadow-sm">
      <input
        type="radio"
        name={name}
        checked={own === value}
        onChange={() => useScreen.setState({ own: value })}
        className="sr-only"
      />
      {text}
    </label>
  )
  return (
    <fieldset className="mb-3 flex gap-1 rounded-lg border border-line bg-field p-1">
      <legend className="sr-only">{t('start.images')}</legend>
      {choice(false, t('start.samples'))}
      {choice(true, t('start.use'))}
    </fieldset>
  )
}

const Card = ({ template, own, open }: { template: TemplateInfo; own: boolean; open: () => void }) => (
  <div className="relative">
    <button
      type="button"
      onClick={open}
      className="group flex w-full overflow-hidden rounded-lg border border-line bg-card text-left hover:border-brand"
    >
      {template.picture && (
        <img
          src={address(`/api/templates/${encodeURIComponent(template.id)}/picture`)}
          alt=""
          className="w-44 shrink-0 object-cover"
        />
      )}
      <span className="min-w-0 p-3">
        <span className="flex items-center gap-2 font-semibold text-sm">
          {template.name}
          <ArrowRight size={14} aria-hidden="true" className="text-faint group-hover:text-brand" />
        </span>
        <span className="mt-1 block text-soft">{template.description}</span>
        <span className="mt-2 block text-faint text-xs">
          {count('count.nodes', template.nodes)}
          {template.download > 0 && ` · ${t('models.missing', { size: size(template.download) })}`}
        </span>
      </span>
    </button>
    {own && (
      <ManualLink page={`template/${template.name}`} className="link absolute right-3 bottom-3 text-xs">
        {t('manual.template')}
        <span className="sr-only">: {template.name}</span>
      </ManualLink>
    )}
  </div>
)
