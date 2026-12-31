import type { MouseEvent, ReactNode } from 'react'
import { previewOf } from '../api/artifacts'
import { address } from '../api/ask'
import type { ModelCard, ModelTrial } from '../api/contracts.gen'
import { t } from '../i18n'
import { seconds } from '../i18n/time'
import { lookAt, type Picture } from '../store/wizard'
import { Box } from '../ui/Box'
import { css, type Paint } from '../viewer/colours'
import { Swatch } from '../viewer/Legend'
import { bestWay } from './card'
import { Below } from './Picture'

/** An answer of the network, and the description that the user gives now. */
export type Answer = {
  trial: ModelTrial
  card: ModelCard
  picture: Picture
  /** The user has changed something since then */
  old: boolean
}

type ResultProps = Answer & {
  /** What was found, in a few words */
  label: string
  /** What lies on top of the picture */
  marks: ReactNode
  /** What was found, and what the user can do if it is wrong */
  children: ReactNode
}

/** The large picture with what the network has found, and below it what there is to say about that. */
export const Result = ({ trial, card, picture, old, label, marks, children }: ResultProps) => (
  <>
    <div className="grid min-h-0 flex-1 place-items-center overflow-hidden rounded-md bg-field [container-type:size]">
      <div
        role="img"
        aria-label={`${picture.name}: ${label}`}
        className={`relative transition-opacity ${old ? 'opacity-50' : ''}`}
        style={{ aspectRatio: trial.ratio, width: `min(100cqw, ${100 * trial.ratio}cqh)` }}
      >
        <Below picture={trial.picture} />
        {marks}
      </div>
    </div>
    <div className="flex max-h-34 shrink-0 gap-3">
      {trial.part && <Overview picture={picture} trial={trial} />}
      <div className="min-w-0 flex-1 space-y-2 overflow-y-auto">
        {children}
        <Advice trial={trial} card={card} />
      </div>
    </div>
  </>
)

/** Where in a large image this part is. A click shows another one. */
function Overview({ picture: { file, artifact }, trial }: { picture: Picture; trial: ModelTrial }) {
  const { part, width, height } = trial
  if (!part) return null
  const [left, top, right, bottom] = part.box.map((share) => 100 * share) as [number, number, number, number]
  const source = artifact ? previewOf(artifact, 256) : address('/api/files/picture', { path: file, size: 256 })
  const look = (event: MouseEvent) => {
    const box = event.currentTarget.getBoundingClientRect()
    // Somebody who has pressed Enter hasn't pointed at anything.
    if (!event.detail) lookAt()
    else lookAt([(event.clientX - box.x) / box.width, (event.clientY - box.y) / box.height])
  }
  return (
    <button
      type="button"
      aria-label={t('wizard.part.map')}
      data-tip={t('wizard.part.map')}
      onClick={look}
      className="relative h-32 max-w-56 shrink-0 cursor-crosshair overflow-hidden rounded bg-field"
      // Not an img. It would say that there is no picture, and a frame around the part is of use all the same.
      style={{ aspectRatio: width / height, background: `center / 100% 100% url("${source}")` }}
    >
      <span
        className="absolute min-h-1.5 min-w-1.5 border-2 border-white outline outline-black forced-color-adjust-none"
        style={{ left: `${left}%`, top: `${top}%`, width: `${right - left}%`, height: `${bottom - top}%` }}
      />
    </button>
  )
}

type SummaryProps = {
  total: string
  groups: { name: string; paint: Paint; amount: string }[]
  /** After the groups, without a colour */
  rest?: string | false
  time: number
}

/** What was found: how much of each class. */
export const Summary = ({ total, groups, rest, time }: SummaryProps) => (
  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
    <span className="font-medium">{total}</span>
    <ul className="contents">
      {groups.map(({ name, paint, amount }) => (
        <li key={name} className="flex items-center gap-1.5">
          <Swatch colour={css(paint)} />
          {name}
          <span className="text-soft tabular-nums">{amount}</span>
        </li>
      ))}
      {rest && <li className="text-soft tabular-nums">{rest}</li>}
    </ul>
    <span className="text-soft">{t('wizard.time', { seconds: seconds(time) })}</span>
  </div>
)

const LARGE = 4 // times wider or higher than what the network gets

/** What the program has noticed, whatever the network finds. */
function Advice({ trial, card }: { trial: ModelTrial; card: ModelCard }) {
  const { said, tried, width, height } = trial
  const { input, looks_at } = card
  const large = looks_at === 'image' && Math.max(width / input.width, height / input.height) > LARGE
  return (
    <>
      {large && <Box look="plain" text={t('wizard.large')} />}
      {said?.map(({ level, text }) => (
        <Box key={text} look={level === 'warning' ? 'warn' : 'plain'} text={text} />
      ))}
      {tried && !tried.found && <Box look="warn" text={t('wizard.tried.nothing')} />}
      {tried?.found && <Box look="plain" text={bestWay(tried, input)} />}
    </>
  )
}
