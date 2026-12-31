import { LifeBuoy } from 'lucide-react'
import { t } from '../i18n'
import { saveProblemReport } from '../store/problem'
import { Button } from '../ui/Button'

/** Wherever somebody may need help */
export const ProblemButton = ({ small }: { small?: boolean }) => (
  <Button icon={LifeBuoy} small={small} className="shrink-0" onClick={saveProblemReport}>
    {t('problem.save')}
  </Button>
)
