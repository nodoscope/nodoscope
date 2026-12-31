import { FolderOpen } from 'lucide-react'
import { inputOf } from '../graph/catalog'
import { stepOf } from '../graph/types'
import { t } from '../i18n'
import { useFlow } from '../store/flow'
import { useInfo } from '../store/library'
import { openDialog } from '../store/screen'
import { Button } from '../ui/Button'

type Props = { node: string; port: string; small?: boolean; className?: string }

/** Wherever the user would miss the files of a node. */
export function ChooseFiles({ node, port, ...rest }: Props) {
  const input = inputOf(useInfo(useFlow((flow) => stepOf(flow.graph, node)?.data.type ?? '')), port)
  if (!input) return null
  return (
    <Button {...rest} icon={FolderOpen} look="main" onClick={() => openDialog({ name: 'files', node, port })}>
      {t('files.choose', { what: input.label.toLowerCase() })}
    </Button>
  )
}
