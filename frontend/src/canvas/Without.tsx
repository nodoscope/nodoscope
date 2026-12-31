import { count, t } from '../i18n'
import { start } from '../store/actions'
import { Button } from '../ui/Button'

/** Items are missing. Only the user can decide to go on without them. */
export const Without = ({ missing }: { missing: string[] }) => (
  <Button small className="mt-1.5" tip={t('run.without.tip')} onClick={() => void start({ without: missing })}>
    {count('run.without', missing.length)}
  </Button>
)
