import { RefreshCw } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { ProblemButton } from '../dialogs/ProblemButton'
import { t } from '../i18n'
import { newFlow } from '../store/files'
import { Button } from '../ui/Button'
import { Messages } from './Messages'

/** Instead of the whole page, if it can't go on. */
export function Stopped() {
  const box = useRef<HTMLElement>(null)
  useEffect(() => box.current?.focus(), []) // what had it is gone
  const beginAgain = () => {
    newFlow() // keeps what isn't saved. The start dialog has it then
    location.reload()
  }
  return (
    <main
      ref={box}
      tabIndex={-1}
      className="relative grid h-full place-content-center justify-items-center gap-3 p-6 text-center outline-none"
    >
      <div role="alert">
        <h1 className="font-semibold text-lg">{t('page.stopped')}</h1>
        <p className="mt-1 max-w-lg text-soft">{t('page.stopped.hint')}</p>
      </div>
      <div className="mt-2 flex flex-wrap justify-center gap-2">
        <Button icon={RefreshCw} look="main" onClick={() => location.reload()}>
          {t('updated.load')}
        </Button>
        <ProblemButton />
        <Button onClick={beginAgain}>{t('page.stopped.empty')}</Button>
      </div>
      <Messages />
    </main>
  )
}
