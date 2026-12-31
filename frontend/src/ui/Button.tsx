import type { LucideIcon } from 'lucide-react'
import type { ButtonHTMLAttributes } from 'react'

type Look = 'main' | 'plain'

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  icon?: LucideIcon
  look?: Look
  small?: boolean
  /** Shown when the pointer rests on it. A button with only an icon needs one: it is also its name. */
  tip?: string
  keys?: string
}

export function Button({ icon: Icon, look, small, tip, keys, className = '', children, ...rest }: Props) {
  const classes = ['button', look, small && 'small', !children && 'square', className].filter(Boolean).join(' ')
  return (
    <button
      type="button"
      className={classes}
      aria-label={children ? undefined : tip}
      aria-description={children ? tip : undefined}
      data-tip={tip}
      data-keys={keys}
      {...rest}
    >
      {Icon && <Icon size={small ? 14 : 16} aria-hidden="true" />}
      {children}
    </button>
  )
}
