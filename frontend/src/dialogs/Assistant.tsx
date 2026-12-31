import { Copy, Plus } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { ask, explain } from '../api/ask'
import type { AssistantSetup } from '../api/contracts.gen'
import { t } from '../i18n'
import { attempt, openDialog, say } from '../store/screen'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { ManualLink } from '../ui/ManualLink'

/** What each program wants to be told */
const PROGRAMS = {
  claude_code: 'claude_code',
  codex: 'codex',
  vs_code: 'line',
  lm_studio: 'file',
  claude_desktop: 'file',
  another: 'file',
} as const satisfies Record<string, keyof AssistantSetup>

type Program = keyof typeof PROGRAMS

/** How the user's AI assistant finds Nodoscope. The server knows the places on this computer. */
export function Assistant() {
  const [setup, setSetup] = useState<AssistantSetup | null>(null)
  const [trouble, setTrouble] = useState('')
  const [program, setProgram] = useState<Program>('claude_code')
  const [group, how] = [useId(), useId()]
  useEffect(() => {
    ask<AssistantSetup>('/api/assistant').then(setSetup, (problem) => setTrouble(explain(problem).message))
  }, [])
  const text = setup?.[PROGRAMS[program]] ?? ''
  const copy = async () => {
    await navigator.clipboard.writeText(text)
    say('good', t('assistant.copied'))
  }
  return (
    <Dialog title={t('assistant')} size="w-[46rem]" onClose={() => openDialog(null)}>
      <p>{t('assistant.about')}</p>
      <fieldset className="mt-4 flex flex-wrap gap-1 rounded-lg border border-line bg-field p-1">
        <legend className="mb-1.5 font-semibold">{t('assistant.program')}</legend>
        {(Object.keys(PROGRAMS) as Program[]).map((each) => (
          <label
            key={each}
            className="flex-1 cursor-pointer whitespace-nowrap rounded-md px-3 py-1.5 text-center font-medium text-soft has-focus-visible:outline-2 has-focus-visible:outline-brand has-checked:bg-card has-checked:text-ink has-checked:shadow-sm"
          >
            <input
              type="radio"
              name={group}
              data-first={program === each || undefined}
              checked={program === each}
              onChange={() => setProgram(each)}
              className="sr-only"
            />
            {t(`assistant.${each}`)}
          </label>
        ))}
      </fieldset>
      {trouble && <p className="mt-3 text-bad">{trouble}</p>}
      {setup && (
        <>
          <p id={how} className="mt-3">
            {t(`assistant.${program}.how`)}
          </p>
          <pre
            // biome-ignore lint/a11y/noNoninteractiveTabindex: it scrolls, and only with the focus the keys do that
            tabIndex={0}
            aria-describedby={how}
            className="mt-2 max-h-64 overflow-auto rounded-md border border-line bg-field p-3 font-mono text-xs"
          >
            {text}
          </pre>
          <div className="mt-2 flex items-center gap-2">
            <Button icon={Copy} look="main" onClick={() => void attempt(copy)}>
              {t('assistant.copy')}
            </Button>
            {program === 'lm_studio' && (
              <a href={setup.lm_studio} className="button">
                <Plus size={16} aria-hidden="true" />
                {t('assistant.lm_studio.add')}
              </a>
            )}
          </div>
        </>
      )}
      <p className="mt-4 text-soft">
        <strong className="font-semibold text-ink">{t('assistant.leaves')}</strong> {t('assistant.leaves.about')}{' '}
        <ManualLink page="guide/assistant">{t('assistant.more')}</ManualLink>
      </p>
    </Dialog>
  )
}
