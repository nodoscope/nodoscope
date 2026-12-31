import { Contrast } from 'lucide-react'
import { useEffect, useId, useMemo, useState } from 'react'
import type { Look } from '../api/artifacts'
import type { Channel, Pyramid } from '../api/contracts.gen'
import { show, t } from '../i18n'
import { setLook, useChoices } from '../store/viewer'
import { Button } from '../ui/Button'
import { Popover } from '../ui/Popover'

/** How an image is shown. The image itself and all measurements stay as they are. */
export function Brightness({ node, about }: { node: string; about: Pyramid }) {
  const changed = useChoices((choices) => !!choices.looks[node])
  return (
    <Popover
      label={t('brightness')}
      width={280}
      button={(target) => (
        <Button icon={Contrast} small look="plain" tip={t('brightness')} aria-pressed={changed} {...target} />
      )}
    >
      {() => <Settings node={node} about={about} />}
    </Popover>
  )
}

const WAIT = 70 // milliseconds without a movement until new pictures are asked for

function Settings({ node, about: { channels, colour } }: { node: string; about: Pyramid }) {
  const given = useChoices((choices) => choices.looks[node])
  const [look, setNow] = useState<Look | undefined>(given)
  useEffect(() => {
    const timer = setTimeout(() => look !== given && setLook(node, look ?? null), WAIT)
    return () => clearTimeout(timer)
  }, [node, look, given])

  const one = look?.channel ?? (colour ? null : 0)
  const chosen = one === null ? channels.slice(0, 3) : channels.filter((_, at) => at === one)
  const range = useMemo(() => rangeOf(chosen), [chosen])
  const [low, high] = [look?.low ?? range.low, look?.high ?? range.high]
  const step = range.whole ? 1 : (range.most - range.least) / 500
  const names = channels.map(({ name }, at) => name || t('brightness.channel.number', { n: at + 1 }))
  return (
    <div className="space-y-2 p-3">
      {channels.length > 1 && (
        <label className="flex items-center justify-between gap-3">
          {t('brightness.channel')}
          <select
            value={one ?? ''}
            onChange={(event) => setNow(event.target.value ? { channel: Number(event.target.value) } : undefined)}
            className="field w-40!"
          >
            {colour && <option value="">{t('brightness.colours')}</option>}
            {names.map((name, at) => (
              <option key={name} value={at}>
                {name}
              </option>
            ))}
          </select>
        </label>
      )}
      <Histogram channels={chosen} range={range} low={low} high={high} />
      <Level
        text={t('brightness.low')}
        value={low}
        range={range}
        step={step}
        onChange={(value) => setNow({ ...look, channel: look?.channel, low: Math.min(value, high - step), high })}
      />
      <Level
        text={t('brightness.high')}
        value={high}
        range={range}
        step={step}
        onChange={(value) => setNow({ ...look, channel: look?.channel, low, high: Math.max(value, low + step) })}
      />
      <div className="flex items-center justify-between gap-3 pt-1">
        <p className="text-2xs text-faint">{t('brightness.about')}</p>
        <Button small disabled={!look} onClick={() => setNow(undefined)}>
          {t('brightness.auto')}
        </Button>
      </div>
    </div>
  )
}

type Range = { least: number; most: number; low: number; high: number; whole: boolean }

/** What the sliders go through. They also reach the automatic values, which can be a little outside. */
function rangeOf(channels: Channel[]): Range {
  const all = (name: 'least' | 'most' | 'low' | 'high') => channels.map((channel) => channel[name])
  const [low, high] = [Math.min(...all('low')), Math.max(...all('high'))]
  const [least, most] = [Math.min(low, ...all('least')), Math.max(high, ...all('most'))]
  return { least, most: Math.max(most, least + 1e-6), low, high, whole: most - least >= 20 }
}

type LevelProps = { text: string; value: number; range: Range; step: number; onChange: (value: number) => void }

function Level({ text, value, range, step, onChange }: LevelProps) {
  const id = useId()
  return (
    <div className="grid grid-cols-2">
      <label htmlFor={id}>{text}</label>
      <output htmlFor={id} className="text-right text-soft tabular-nums">
        {show(range.whole ? Math.round(value) : value)}
      </output>
      <input
        id={id}
        type="range"
        min={range.least}
        max={range.most}
        step={step}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
        className="col-span-2 mx-0 min-w-0"
      />
    </div>
  )
}

const [WIDTH, HEIGHT, BARS] = [256, 64, 64] // as many bars as the server counts

/** How many pixels have which brightness. The height is the square root of the number, or a dark background would hide
 * everything else. */
function Histogram({ channels, range, low, high }: { channels: Channel[]; range: Range; low: number; high: number }) {
  const path = useMemo(() => {
    const bars = new Array<number>(BARS).fill(0)
    for (const { counts, least, most } of channels) {
      counts.forEach((count, at) => {
        const value = least + ((at + 0.5) / counts.length) * (most - least)
        const bar = Math.floor(((value - range.least) / (range.most - range.least)) * BARS)
        bars[Math.min(BARS - 1, Math.max(0, bar))] = (bars[Math.min(BARS - 1, Math.max(0, bar))] ?? 0) + count
      })
    }
    const top = Math.sqrt(Math.max(1, ...bars))
    const wide = WIDTH / BARS
    return bars
      .map((count, at) => {
        const height = (Math.sqrt(count) / top) * (HEIGHT - 2)
        return count ? `M${at * wide} ${HEIGHT}v${-height}h${wide}v${height}z` : ''
      })
      .join('')
  }, [channels, range])
  const at = (value: number) => ((value - range.least) / (range.most - range.least)) * WIDTH
  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      role="img"
      aria-label={t('brightness.histogram', { low, high })}
      className="block w-full rounded bg-field px-2" // so that its lines are above the knobs of the sliders
    >
      <path d={path} fill="var(--soft)" />
      <rect x={0} width={Math.max(0, at(low))} height={HEIGHT} fill="var(--field)" opacity={0.72} />
      <rect x={at(high)} width={Math.max(0, WIDTH - at(high))} height={HEIGHT} fill="var(--field)" opacity={0.72} />
      {[low, high].map((value, side) => (
        <line
          key={side === 0 ? 'low' : 'high'}
          x1={at(value)}
          x2={at(value)}
          y2={HEIGHT}
          stroke="var(--brand)"
          strokeWidth={1.5}
        />
      ))}
    </svg>
  )
}
