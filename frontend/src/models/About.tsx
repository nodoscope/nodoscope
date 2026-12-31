import { CircleCheck, CircleHelp, CircleX, type LucideIcon } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import type { ModelCard } from '../api/contracts.gen'
import { count, t } from '../i18n'
import { seconds, size } from '../i18n/time'
import { pixelText } from '../i18n/units'
import { Button } from '../ui/Button'
import { siteOf } from './card'

type Commercial = NonNullable<ModelCard['commercial']>

const MAY: Record<Commercial, { icon: LucideIcon; colour: string }> = {
  yes: { icon: CircleCheck, colour: 'text-good' },
  unclear: { icon: CircleHelp, colour: 'text-stale' },
  no: { icon: CircleX, colour: 'text-bad' },
}

/** Everything that a user should know before they use a model. `fits`: is there enough free memory for it now? */
export function About({ card, fits = null }: { card: ModelCard; fits?: boolean | null }) {
  const { licence, licence_note: note, commercial = 'unclear', file, memory_mb: memory, seconds: time, input } = card
  const { icon: Icon, colour } = MAY[commercial]
  const needs = memory ? t('card.memory.value', { size: size(1e6 * memory) }) : ''
  const enough = fits === null ? '' : t(fits ? 'card.memory.enough' : 'card.memory.short')
  return (
    <div className="space-y-3">
      {card.about && <p className="max-w-prose text-soft">{card.about}</p>}
      <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-2">
        <Fact name={t('card.finds')}>
          <Classes names={card.classes.filter(Boolean)} />
        </Fact>
        <Fact name={t('card.sees')}>{seesText(card)}</Fact>
        <Fact name={t('card.licence')}>
          {licence || t('card.licence.none')}
          {note && <span className="block text-soft">{note}</span>}
        </Fact>
        <Fact name={t('card.commercial')}>
          <span className="flex items-center gap-1.5">
            <Icon size={14} aria-hidden="true" className={`shrink-0 ${colour}`} />
            {t(`card.commercial.${commercial}`)}
          </span>
        </Fact>
        {card.trained_on && <Fact name={t('card.trained')}>{card.trained_on}</Fact>}
        {card.accuracy && <Fact name={t('card.accuracy')}>{card.accuracy}</Fact>}
        {time && (
          <Fact name={t('card.speed')}>
            {t('card.speed.value', { seconds: seconds(time), width: input.width, height: input.height })}
          </Fact>
        )}
        {needs && (
          <Fact name={t('card.memory')}>
            {needs} {enough && <span className={fits ? 'text-soft' : 'text-bad'}>{enough}</span>}
          </Fact>
        )}
        <Fact name={t('card.file')}>{[file.name, size(file.bytes)].join(', ')}</Fact>
        {card.page && (
          <Fact name={t('card.page')}>
            <Out url={card.page}>{siteOf(card.page)}</Out>
          </Fact>
        )}
        {!!card.cite?.length && (
          <Fact name={t('card.cite')}>
            {card.cite.map((doi) => (
              <Out key={doi} url={`https://doi.org/${doi}`}>
                {doi}
              </Out>
            ))}
          </Fact>
        )}
      </dl>
    </div>
  )
}

const Fact = ({ name, children }: { name: string; children: ReactNode }) => (
  <>
    <dt className="text-soft">{name}</dt>
    <dd className="min-w-0 break-words">{children}</dd>
  </>
)

/** The other site doesn't hear where the user comes from. */
const Out = ({ url, children }: { url: string; children: string }) => (
  <a href={url} target="_blank" rel="noreferrer" className="block w-fit text-brand underline underline-offset-2">
    {children}
  </a>
)

function seesText({ input: { width, height }, looks_at: at, pixel_size, coarsest, unit = 'cm' }: ModelCard): string {
  const text = (metres: number) => pixelText({ x: metres, y: metres, unit })
  if (at === 'image') return t('card.sees.image', { width, height })
  if (!pixel_size) return t('card.sees.tiles', { width, height })
  const parts = t('card.sees.scaled', { width, height, size: text(pixel_size) })
  return coarsest ? `${parts}. ${t('card.sees.coarsest', { size: text(coarsest) })}` : parts
}

const FEW = 16

/** Some models know many things. */
function Classes({ names }: { names: string[] }) {
  const [all, setAll] = useState(false)
  const shown = all || names.length <= FEW + 4 ? names : names.slice(0, FEW)
  return (
    <>
      {shown.join(', ')}{' '}
      {shown.length < names.length && (
        <Button small look="plain" className="h-5!" onClick={() => setAll(true)}>
          {count('card.finds.more', names.length - shown.length)}
        </Button>
      )}
    </>
  )
}
