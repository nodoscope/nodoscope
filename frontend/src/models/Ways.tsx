import { useMemo } from 'react'
import type { ModelCard, SeenWay } from '../api/contracts.gen'
import { t } from '../i18n'
import { type Compared, chooseWay } from '../store/wizard'
import { brightnessOf, isBlueFirst, isColoured } from './card'
import { Below, Painted } from './Picture'
import { areasOf, unpacked } from './pixels'

type Props = { compared: Compared; card: ModelCard; onChoose: () => void }

/** What the model says of the image in each usual way. No number tells which one is right, but a person sees it. */
export const Ways = ({ compared, card, onChoose }: Props) => (
  <div className="min-h-0 flex-1 overflow-y-auto pr-1">
    <h3 className="font-semibold">{t('wizard.compare.title')}</h3>
    <p className="mt-0.5 mb-3 max-w-prose text-soft">{t('wizard.compare.about')}</p>
    <ul aria-label={t('wizard.compare.title')} className="grid grid-cols-4 gap-2 max-[900px]:grid-cols-2">
      {compared.ways.map((way) => (
        <li key={wordsFor(way).join()}>
          <Way way={way} card={card} compared={compared} onChoose={onChoose} />
        </li>
      ))}
    </ul>
  </div>
)

/** Black and white, and the order of the colours. */
const wordsFor = ({ input }: Pick<SeenWay, 'input'>) => [
  t(`light.${brightnessOf(input)}`),
  isColoured(input) ? t(isBlueFirst(input) ? 'wizard.order.blue' : 'wizard.order.red') : '',
]

function Way({ way, card, compared, onChoose }: Props & { way: SeenWay }) {
  const { picture, ratio, colours } = compared.trial
  const pixels = useMemo(() => unpacked(way.pixels), [way])
  const areas = useMemo(() => areasOf(pixels, card, colours), [pixels, card, colours])
  const [light, order] = wordsFor(way)
  const now = wordsFor(way).join() === wordsFor(card).join()
  return (
    <button
      type="button"
      aria-pressed={now}
      onClick={() => {
        if (!now) chooseWay(way.input)
        onChoose()
      }}
      className={`block w-full rounded-md border-2 p-1 text-left text-xs hover:bg-hover ${now ? 'border-brand' : 'border-line'}`}
    >
      <span className="relative block overflow-hidden rounded-sm" style={{ aspectRatio: ratio }}>
        <Below picture={picture} />
        <Painted pixels={pixels} areas={areas} colours={colours} />
      </span>
      <span className="mt-1 block font-medium">{light}</span>
      <span className="block text-soft">{order}</span>
    </button>
  )
}
