import { X } from 'lucide-react'
import { type ReactNode, useLayoutEffect, useRef } from 'react'
import { t } from '../i18n'
import { Messages } from '../panels/Messages'
import { Button } from './Button'

type Props = {
  title: string
  onClose: () => void
  /** Classes for its size */
  size?: string
  children: ReactNode
  /** Buttons at the bottom */
  footer?: ReactNode
  /** Changes when something else is in it. The focus goes to its beginning again */
  page?: string
  /** A click beside it doesn't close it, because the user would lose what they have written */
  stays?: boolean
}

/** The browser keeps the focus inside, closes it with Escape and gives the focus back. */
export function Dialog({ title, onClose, size = 'w-[32rem]', children, footer, page = '', stays = false }: Props) {
  const box = useRef<HTMLDialogElement>(null)
  // Not useEffect: it would close the dialog after it has left the page, and then the browser forgets the focus.
  useLayoutEffect(() => {
    const dialog = box.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  // biome-ignore lint/correctness/useExhaustiveDependencies: `page` says that there is something else in it
  useLayoutEffect(() => {
    // The browser would choose the button that closes it.
    const first = box.current?.querySelector<HTMLElement>('[data-first]') ?? box.current
    first?.focus()
  }, [page])
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: Escape closes it too
    <dialog
      ref={box}
      tabIndex={-1}
      aria-label={title}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        if (event.target === box.current && !stays) onClose() // beside it
      }}
      className={`m-auto max-h-[88vh] max-w-[94vw] rounded-xl border border-line bg-panel p-0 text-ink shadow-pop outline-none ${size}`}
    >
      <div className="flex max-h-[88vh] flex-col">
        <header className="flex items-center justify-between border-line border-b py-2 pr-2 pl-4">
          <h2 className="font-semibold text-sm">{title}</h2>
          <Button icon={X} look="plain" tip={t('close')} onClick={onClose} />
        </header>
        <div className="min-h-0 flex-1 overflow-auto p-4">{children}</div>
        {footer && (
          <footer className="flex items-center justify-end gap-2 border-line border-t px-4 py-3">{footer}</footer>
        )}
      </div>
      <Messages inDialog />
    </dialog>
  )
}
