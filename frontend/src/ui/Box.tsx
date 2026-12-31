import type { ReactNode } from 'react'

const LOOK = {
  bad: 'border-bad/50 bg-bad/10',
  warn: 'border-stale/50 bg-stale/10',
  plain: 'border-line bg-field',
}

type Props = { look: keyof typeof LOOK; text: string; hint?: string; className?: string; children?: ReactNode }

/** Something the user should know about a node or a result. Its text can be selected and copied. */
export const Box = ({ look, text, hint, className = '', children }: Props) => (
  <div className={`cursor-text select-text break-words rounded-md border px-2 py-1.5 ${LOOK[look]} ${className}`}>
    <p>{text}</p>
    {hint && <p className="mt-0.5 text-soft">{hint}</p>}
    {children}
  </div>
)
