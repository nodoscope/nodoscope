import type { TemplateInfo } from '../api/contracts.gen'
import { reach } from '../api/reach'
import { t } from '../i18n'
import { useFlow } from '../store/flow'

export type State = 'loading' | 'ready' | 'broken'

/** Above the editor, so that nobody takes the recording for the program. */
export function Bar({ state, templates }: { state: State; templates: TemplateInfo[] }) {
  const open = useFlow(({ graph }) => graph.name)
  return (
    <aside
      aria-label={t('demo.label')}
      className="flex flex-wrap items-center gap-x-4 gap-y-1 bg-brand px-3 py-2 text-on-brand text-sm"
    >
      <p role="status" className="min-w-60 flex-1">
        {t(`demo.${state}`)}
        <span className="min-[700px]:hidden"> {t('demo.small')}</span>
      </p>
      {templates.length > 0 && (
        <nav aria-label={t('demo.workflows')} className="flex flex-wrap gap-1">
          {templates.map(({ id, name }) => (
            <a
              key={id}
              href={`?show=${id}`}
              aria-current={name === open ? 'page' : undefined}
              className="rounded-md px-2.5 py-1 underline hover:bg-black/15 aria-[current=page]:bg-black/25 aria-[current=page]:font-semibold aria-[current=page]:no-underline"
            >
              {name}
            </a>
          ))}
        </nav>
      )}
      <a href={reach.manual} className="underline">
        {t('demo.more')}
      </a>
      <a href={`${reach.manual}credits/`} className="underline">
        {t('demo.credits')}
      </a>
      <a href={`${reach.manual}guide/install/`} className="rounded-md bg-on-brand px-3 py-1 font-semibold text-brand">
        {t('demo.get')}
      </a>
    </aside>
  )
}
