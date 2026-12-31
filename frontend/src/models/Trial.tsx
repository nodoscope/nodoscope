import { Grid2x2, Shuffle } from 'lucide-react'
import { useId, useState } from 'react'
import { t } from '../i18n'
import { isAnswered, lookAt, tryAgain, useWizard, waysToCompare } from '../store/wizard'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { Classes } from './Classes'
import { Objects } from './Objects'
import { Ways } from './Ways'

/** What the network finds in an image, as far as the user's description of it goes. */
export function Trial({ onChoose }: { onChoose: () => void }) {
  const state = useWizard()
  const { card, picture, coming, trial, problem, trying } = state
  const compared = waysToCompare(state)
  const [comparing, setComparing] = useState(false)
  const id = useId()
  if (!picture) {
    return (
      <section
        aria-label={t('wizard.try')}
        className="grid place-content-center justify-items-start gap-3 rounded-md bg-field p-8"
      >
        <p className="max-w-sm text-soft">{t('wizard.try.about')}</p>
        <Button look="main" onClick={onChoose}>
          {t('wizard.image')}
        </Button>
        <p role="status" className="text-run">
          {coming && t('wizard.coming', { name: coming })}
        </p>
      </section>
    )
  }
  const answer = trial && card && { trial, card, picture, old: !isAnswered(state) }
  return (
    <section aria-label={t('wizard.try')} className="flex min-h-0 min-w-0 flex-col gap-2 max-[900px]:h-[60vh]">
      <div className="flex shrink-0 items-center gap-2">
        <span className="min-w-0 truncate font-medium">{picture.name}</span>
        <Button small onClick={onChoose}>
          {t('wizard.image.change')}
        </Button>
        {trial?.part && (
          <Button small icon={Shuffle} onClick={() => lookAt()}>
            {t('wizard.part')}
          </Button>
        )}
        {compared && (
          <Button small icon={Grid2x2} id={id} onClick={() => setComparing(!comparing)}>
            {t(comparing ? 'wizard.compare.back' : 'wizard.compare')}
          </Button>
        )}
        <span role="status" className="ml-auto shrink-0 text-run">
          {coming
            ? t('wizard.coming', { name: coming })
            : trying && t(trying === 'search' ? 'wizard.searching' : 'wizard.trying')}
        </span>
      </div>
      {problem && (
        <Box look="bad" text={problem.message} hint={problem.hint}>
          <Button small className="mt-1.5" onClick={tryAgain}>
            {t('load.again')}
          </Button>
        </Box>
      )}
      {card && compared && comparing ? (
        <Ways
          compared={compared}
          card={card}
          onChoose={() => {
            setComparing(false)
            document.getElementById(id)?.focus() // the picture goes away
          }}
        />
      ) : answer?.trial.pixels ? (
        <Classes {...answer} said={answer.trial.pixels} />
      ) : answer ? (
        <Objects {...answer} />
      ) : (
        <div className="min-h-0 flex-1 rounded-md bg-field" />
      )}
    </section>
  )
}
