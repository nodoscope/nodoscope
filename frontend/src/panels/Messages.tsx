import { CircleCheck, CircleX, Info, LoaderCircle, X } from 'lucide-react'
import { ProblemButton } from '../dialogs/ProblemButton'
import { t } from '../i18n'
import { dismiss, useScreen } from '../store/screen'
import { Button } from '../ui/Button'

const LOOK = {
  info: { icon: Info, look: 'text-run' },
  good: { icon: CircleCheck, look: 'text-good' },
  bad: { icon: CircleX, look: 'text-bad' },
  work: { icon: LoaderCircle, look: 'text-run animate-spin' },
}

/**
 * While a dialog is open, they are in there, because nothing else can be used. What they offer leads away from it, so
 * that has to wait.
 */
export function Messages({ inDialog = false }: { inDialog?: boolean }) {
  const messages = useScreen((screen) => screen.messages)
  return (
    <div
      role="status"
      aria-live="polite"
      // Above the tools of the canvas, if there is no room beside them.
      className="pointer-events-none absolute inset-x-0 bottom-15 z-20 flex flex-col items-center gap-2 px-3 @5xl:bottom-3 [dialog_&]:fixed [dialog_&]:bottom-3"
    >
      {messages.map(({ id, level, text, hint, action, ours }) => {
        const { icon: Icon, look } = LOOK[level]
        return (
          <div
            key={id}
            className="pointer-events-auto flex max-w-xl items-start gap-2.5 rounded-lg border border-line bg-panel py-2 pr-2 pl-3 shadow-pop"
          >
            <Icon size={16} aria-hidden="true" className={`mt-0.5 shrink-0 ${look}`} />
            <div className="min-w-0 select-text py-0.5">
              <p className="break-words">{text}</p>
              {hint && <p className="break-words text-soft">{hint}</p>}
            </div>
            {action && !inDialog && (
              <Button
                small
                className="shrink-0"
                onClick={() => {
                  dismiss(id)
                  action.run()
                }}
              >
                {action.label}
              </Button>
            )}
            {ours && <ProblemButton small />}
            <Button icon={X} small look="plain" tip={t('close')} onClick={() => dismiss(id)} />
          </div>
        )
      })}
    </div>
  )
}
