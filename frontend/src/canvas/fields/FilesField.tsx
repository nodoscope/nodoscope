import { FolderOpen, X } from 'lucide-react'
import type { Input, JsonValue } from '../../api/contracts.gen'
import { SAMPLE } from '../../graph/files'
import { count, t } from '../../i18n'
import { setParam } from '../../store/actions'
import { openDialog } from '../../store/screen'
import { Button } from '../../ui/Button'

/** Files that the user chooses on the node itself, instead of connecting a wire. */
export function FilesField({ node, port, value }: { node: string; port: Input; value: JsonValue | undefined }) {
  const chosen = describe(value)
  return (
    <div className="nodrag nopan flex items-center gap-1 px-3 py-0.5">
      <Button
        icon={FolderOpen}
        small
        className="min-w-0 flex-1 justify-start!"
        tip={chosen?.whole ?? port.help}
        onClick={() => openDialog({ name: 'files', node, port: port.name })}
      >
        {chosen && <span className="sr-only">{port.label}: </span>}
        <span className={`truncate font-normal ${chosen ? '' : port.optional ? 'text-soft' : 'text-stale'}`}>
          {chosen?.short ?? t('files.choose', { what: port.label.toLowerCase() })}
        </span>
      </Button>
      {chosen && (
        <Button icon={X} small look="plain" tip={t('files.clear')} onClick={() => setParam(node, port.name, null)} />
      )}
    </div>
  )
}

/** What is chosen, in a few words: a path, a pattern, a sample or a list of files. */
export function describe(value: JsonValue | undefined): { short: string; whole: string } | null {
  if (Array.isArray(value)) {
    const paths = value.map(String)
    if (!paths.length) return null
    if (paths.length > 1) {
      const whole = paths.length > 12 ? [...paths.slice(0, 12), '…'] : paths
      return { short: count('files.several', paths.length), whole: whole.join('\n') }
    }
    return describe(paths[0])
  }
  if (typeof value !== 'string' || !value) return null
  if (value.startsWith(SAMPLE)) {
    const name = value.slice(SAMPLE.length)
    return { short: t('files.sample', { name }), whole: t('files.sample', { name }) }
  }
  const parts = value.split(/[\\/]+/).filter(Boolean)
  const last = parts.at(-1) ?? value
  // "*.tif" alone says little, so the folder is part of it.
  return { short: last.includes('*') ? parts.slice(-2).join('/') : last, whole: value }
}
