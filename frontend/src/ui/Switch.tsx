import type { ButtonHTMLAttributes } from 'react'

type Props = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'value' | 'onChange'> & {
  value: boolean
  change: (value: boolean) => void
}

export const Switch = ({ value, change, ...rest }: Props) => (
  <button
    type="button"
    role="switch"
    aria-checked={value}
    onClick={() => change(!value)}
    className={`flex h-4.5 w-8 shrink-0 items-center rounded-full border border-line p-px transition-colors forced-color-adjust-none ${value ? 'justify-end bg-brand' : 'justify-start bg-field'}`}
    {...rest}
  >
    <span className={`size-3.5 rounded-full ${value ? 'bg-on-brand' : 'bg-faint'}`} />
  </button>
)
