import { useMemo } from 'react'
import type { ModelTrial } from '../api/contracts.gen'
import { count, show, t } from '../i18n'
import { Box } from '../ui/Box'
import { css, type Paint } from '../viewer/colours'
import { counted, doubled } from './card'
import { type Answer, Result, Summary } from './Result'

const MOST = 500 // objects in an answer
const MANY = 0.2 // so many of the boxes have a better one in the same place

/** The objects that a network has found, each with its outline. */
export function Objects(answer: Answer) {
  const { trial, card } = answer
  const { objects } = trial
  const { shown, groups } = useMemo(() => counted(objects, trial.card.classes, card), [objects, trial, card])
  const total = count('count.objects', shown.length)
  const amounts = groups.map((group) => ({ ...group, amount: show(group.count) }))
  return (
    <Result {...answer} label={total} marks={<Outlines shown={shown} />}>
      <Summary total={total} groups={amounts} time={trial.seconds} />
      {!objects.length && <Box look="warn" text={t('wizard.nothing')} />}
      {!shown.length && objects.length > 0 && (
        <Box look="warn" text={objects.length < MOST ? count('wizard.low', objects.length) : t('wizard.lows')} />
      )}
      {doubled(shown) > MANY * shown.length && <Box look="warn" text={t('wizard.double')} />}
    </Result>
  )
}

const FEW = 25 // names that can be read

function Outlines({ shown }: Pick<ReturnType<typeof counted>, 'shown'>) {
  const lines = new Map<Paint, string>()
  for (const each of shown) lines.set(each.paint, (lines.get(each.paint) ?? '') + lineOf(each))
  const line = { fill: 'none', vectorEffect: 'non-scaling-stroke' } as const
  return (
    <>
      <svg
        aria-hidden="true"
        viewBox="0 0 1 1"
        preserveAspectRatio="none"
        className="absolute inset-0 size-full forced-color-adjust-none"
      >
        {/* A dark edge, because an image can have any colour. */}
        <path d={[...lines.values()].join('')} stroke="#000" strokeOpacity={0.7} strokeWidth={4} {...line} />
        {[...lines].map(([paint, path]) => (
          <path key={css(paint)} d={path} stroke={css(paint)} strokeWidth={2} {...line} />
        ))}
      </svg>
      {shown.length <= FEW &&
        shown.map(({ name: what, score, box: [left, top] }) => (
          <span
            key={`${what} ${left} ${top} ${score}`}
            className={`absolute whitespace-nowrap rounded-xs bg-black/70 px-1 text-2xs text-white ${top > 0.05 ? '-translate-y-full' : ''}`}
            style={{ left: `${100 * left}%`, top: `${100 * top}%` }}
          >
            {what} {show(Math.round(100 * score) / 100)}
          </span>
        ))}
    </>
  )
}

/** A box, or the outline inside of it. */
function lineOf({ box: [left, top, right, bottom], outline }: ModelTrial['objects'][number]): string {
  if (!outline.length) return `M${left} ${top}H${right}V${bottom}H${left}Z`
  const ring = (points: number[]) => points.map((value, at) => (at % 2 ? `${value}` : `${at ? 'L' : 'M'}${value} `))
  return outline.map((points) => `${ring(points).join('')}Z`).join('')
}
