import { BrainCircuit } from 'lucide-react'
import type { Input, JsonValue } from '../../api/contracts.gen'
import { t } from '../../i18n'
import { useCard } from '../../store/models'
import { openDialog } from '../../store/screen'
import { Button } from '../../ui/Button'

/** The trained network that a node uses. A dialog says what each one finds, and who may use it. */
export function ModelField({ node, port, value }: { node: string; port: Input; value: JsonValue | undefined }) {
  const id = typeof value === 'string' ? value : ''
  const card = useCard(id)
  return (
    <div className="nodrag nopan flex px-3 py-0.5">
      <Button
        icon={BrainCircuit}
        small
        className="min-w-0 flex-1 justify-start!"
        tip={card?.about || port.help}
        onClick={() => openDialog({ name: 'models', node, port: port.name })}
      >
        {id && <span className="sr-only">{port.label}: </span>}
        <span className={`truncate font-normal ${id ? '' : 'text-stale'}`}>
          {card?.name ?? (id || t('model.choose'))}
        </span>
      </Button>
    </div>
  )
}
