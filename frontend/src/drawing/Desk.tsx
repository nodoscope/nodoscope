import { Redo2, Undo2 } from 'lucide-react'
import { type ReactNode, useEffect } from 'react'
import type { Look } from '../api/artifacts'
import type { Pyramid, Sheet } from '../api/contracts.gen'
import { keysOf } from '../canvas/keys'
import { count, t } from '../i18n'
import { rasterText } from '../i18n/units'
import { redo, undo } from '../store/actions'
import { useFlow } from '../store/flow'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { usesKeys } from '../ui/focus'
import { useLooking } from '../viewer/looking'
import { Age } from '../viewer/Notices'
import { Facts } from '../viewer/Others'
import type { Spot } from '../viewer/place'
import { Split } from '../viewer/Split'
import { Tools } from '../viewer/Tools'
import { type Base, type Lost, leftOver, renamed, withoutSheets } from './sheets'

// What drawing areas and setting points have in common.

export type Work = {
  /** The node that the drawing belongs to */
  node: string
  /** The node whose image is below it */
  from: string
  image: { id: string; about: Pyramid; look?: Look }
  base: Base
  sheets: Sheet[]
  /** Changes with the same `merge` shortly after each other are one step for undo. Without it, each one is a step */
  change: (sheets: Sheet[], merge?: string) => void
}

type Props = Pick<Work, 'from' | 'image'> & {
  /** What the user can do, above the picture */
  bar: ReactNode
  picture: ReactNode
  /** What Undo does before it changes the drawing itself */
  back?: (() => void) | null
  facts: string
  /** Below or beside the picture */
  children: ReactNode
}

/** Who uses the keyboard goes on with it: the arrow keys move the picture below a cross, and Enter is a click there. */
export function goToPicture() {
  if (usesKeys()) document.querySelector<HTMLElement>('.picture canvas')?.focus()
}

export function Desk({ from, image, bar, picture, back, facts, children }: Props) {
  // From the button of the node, or when the button that got the image has gone.
  useEffect(() => {
    if (!document.activeElement?.closest('.viewer')) goToPicture()
  }, [])
  const [before, after] = [useFlow((flow) => flow.past.length > 0), useFlow((flow) => flow.future.length > 0)]
  const above = (
    <>
      <Tools node={from} about={image.about} found ruler={false}>
        <Age node={from} />
      </Tools>
      <div role="toolbar" aria-label={t('draw.tools')} className="flex shrink-0 items-center gap-1 px-1.5 pb-1.5">
        {bar}
        <span className="flex-1" />
        <Button
          icon={Undo2}
          small
          look="plain"
          tip={t('undo')}
          keys={keysOf('undo')}
          disabled={!back && !before}
          onClick={back ?? undo}
        />
        <Button
          icon={Redo2}
          small
          look="plain"
          tip={t('redo')}
          keys={keysOf('redo')}
          disabled={!!back || !after}
          onClick={redo}
        />
      </div>
      {picture}
    </>
  )
  return (
    <>
      <Split picture={above}>{children}</Split>
      <Facts text={facts} />
    </>
  )
}

/** For the footer, and for people who can't see the picture. */
export const factsOf = (drawn: string | null, { width, height, pixel }: Base): string =>
  [drawn, rasterText({ width, height, pixel_size: pixel, bands: 1, dtype: '' }, false)].filter(Boolean).join(' · ')

const NEAR = 90 // pixels from the edge

/**
 * What to do next. It lies on the picture, so nothing moves when it changes, and it goes to the other edge when the
 * pointer comes near.
 */
export function Hint({ text, pointer, low = false }: { text: string; pointer: Spot | null; low?: boolean }) {
  const height = useLooking((looking) => looking.frame.height)
  const near = pointer !== null && (low ? height - pointer.y : pointer.y) < NEAR
  return (
    <p
      role="status"
      className={`pointer-events-none absolute inset-x-2 mx-auto w-fit rounded-md bg-black/75 px-2.5 py-1 text-center text-white ${low !== near ? 'bottom-12' : 'top-2'}`}
    >
      {text}
    </p>
  )
}

/** Drawings for this image that don't fit on it, and those for images that aren't there any more. */
export function NotShown({ lost, sheets, base, change }: { lost: Lost[] } & Pick<Work, 'sheets' | 'base' | 'change'>) {
  const left = leftOver(sheets, base)
  const whatIn = ({ areas, points }: { areas: number; points: number }) =>
    areas ? count('count.regions', areas) : count('count.points', points)
  const remove = (at: number[]) => (
    <Button small className="mt-1.5" onClick={() => change(withoutSheets(sheets, at))}>
      {t('draw.lost.remove')}
    </Button>
  )
  return (
    <>
      {lost.map(({ sheet, why, size, ...found }) => {
        const [width, height] = size ?? [0, 0]
        const text = t(`draw.lost.${why}`, { what: whatIn(found), width, height })
        return (
          <Box key={sheet} look="warn" className="m-2" text={text}>
            {remove([sheet])}
          </Box>
        )
      })}
      {left && (
        <Box
          look="warn"
          className="m-2"
          text={count('draw.left', left.images.length, { what: whatIn(left), name: left.images[0] ?? '' })}
        >
          <div className="flex flex-wrap gap-x-1.5">
            {left.fits && (
              <Button
                small
                className="mt-1.5"
                tip={t('draw.left.take.tip')}
                onClick={() => change(renamed(sheets, left.sheets, base))}
              >
                {t('draw.left.take')}
              </Button>
            )}
            {remove(left.sheets)}
          </div>
        </Box>
      )}
    </>
  )
}
