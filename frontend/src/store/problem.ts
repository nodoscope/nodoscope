import { address } from '../api/ask'
import { t } from '../i18n'
import { say } from './screen'
import { useStatus } from './status'

/** A text for whoever helps the user, as a download. The server writes it, because it knows why something failed. */
export function saveProblemReport() {
  const link = document.createElement('a')
  link.href = address('/api/problem-report', { results: useStatus.getState().check?.id })
  link.download = '' // so that the page stays, whatever the server answers
  link.click()
  say('info', t('problem.saved'))
}
