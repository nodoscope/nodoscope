import { useState } from 'react'
import { t } from '../i18n'
import { setText } from '../store/actions'
import { approach, focusNode } from './view'

/** A name that can be changed with a double click. */
export function Title({
  id,
  text,
  usual,
  className = '',
}: {
  id: string
  text: string
  usual?: string
  className?: string
}) {
  const [typed, setTyped] = useState<string | null>(null)
  if (typed === null) {
    return (
      // biome-ignore lint/a11y/noStaticElementInteractions: the menu of the node has "Rename" too
      <span
        id={`title-${id}`}
        className={`truncate ${className}`}
        title={text}
        data-title={id}
        onDoubleClick={(event) => {
          event.stopPropagation()
          setTyped(text)
        }}
      >
        {text}
      </span>
    )
  }
  const finish = () => {
    if (typed !== text) setText(id, typed.trim() === usual ? '' : typed)
    setTyped(null)
  }
  return (
    <input
      // biome-ignore lint/a11y/noAutofocus: the user has just asked to type here
      autoFocus
      id={`title-${id}`}
      aria-label={t('rename')}
      className={`field nodrag nopan ${className}`}
      value={typed}
      onChange={(event) => setTyped(event.target.value)}
      onFocus={(event) => event.target.select()}
      onBlur={finish}
      onKeyDown={(event) => {
        event.stopPropagation()
        if (event.key === 'Enter')
          focusNode(id) // which ends the typing
        else if (event.key === 'Escape') {
          setTyped(null)
          setTimeout(() => focusNode(id))
        }
      }}
    />
  )
}

/** Starts typing a new name, for "Rename" in a menu. */
export function rename(id: string) {
  approach(id)
  const title = document.querySelector(`[data-title="${CSS.escape(id)}"]`)
  title?.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }))
}
