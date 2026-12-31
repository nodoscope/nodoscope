import { ExternalLink } from 'lucide-react'
import type { ReactNode } from 'react'
import { reach } from '../api/reach'
import { t } from '../i18n'
import { useLibrary } from '../store/library'

type Props = {
  /** Its name, as in Library.manual */
  page: string
  /** A title on this page, as in its address */
  at?: string
  className?: string
  children: ReactNode
}

/** Opens a page of the manual in a new tab. There is no link if this server doesn't have the page. */
export function ManualLink({ page, at = '', className = 'link', children }: Props) {
  const place = useLibrary(({ manual }) => (Object.hasOwn(manual, page) ? manual[page] : undefined))
  if (place === undefined) return null
  return (
    <a href={`${reach.manual}${place}${at && `#${at}`}`} target="_blank" rel="noreferrer" className={className}>
      {children}
      <ExternalLink size={13} role="img" aria-label={t('manual.tab')} className="ml-1 inline shrink-0 align-[-2px]" />
    </a>
  )
}
