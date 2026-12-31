import { useMemo } from 'react'
import type { SeenPixels } from '../api/contracts.gen'
import { count, t } from '../i18n'
import { shareText } from '../i18n/units'
import { Box } from '../ui/Box'
import { Painted } from './Picture'
import { areasOf, unpacked } from './pixels'
import { type Answer, Result, Summary } from './Result'

/** What a network says of every pixel, with a colour for each class. */
export function Classes({ said, ...answer }: Answer & { said: SeenPixels }) {
  const { card, trial } = answer
  const { colours, seconds } = trial
  const pixels = useMemo(() => unpacked(said), [said])
  const found = useMemo(() => areasOf(pixels, card, colours), [pixels, card, colours])
  const { areas, rest, low } = found
  const total = count('count.classes', areas.length)
  const amounts = areas.map((area) => ({ ...area, amount: shareText(area.share) }))
  const nothing = rest > 0 && `${t('wizard.rest')} ${shareText(rest)}`
  return (
    <Result {...answer} label={total} marks={<Painted pixels={pixels} areas={found} colours={colours} />}>
      <Summary total={total} groups={amounts} rest={nothing} time={seconds} />
      {!areas.length && <Box look="warn" text={t(low ? 'wizard.low.pixels' : 'wizard.nothing.pixels')} />}
    </Result>
  )
}
