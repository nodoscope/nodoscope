import { t } from '.'

/** "0.04 s", "0.6 s", "40 s", "3 min 5 s", "2 h 4 min" */
export function seconds(value: number): string {
  if (value < 0.095) return t('time.seconds', { s: value.toPrecision(1) })
  if (value < 9.95) return t('time.seconds', { s: value.toFixed(1) })
  const whole = Math.round(value)
  if (whole < 60) return t('time.seconds', { s: whole })
  const minutes = Math.floor(whole / 60)
  if (minutes < 60) return t('time.minutes', { min: minutes, s: whole % 60 })
  return t('time.hours', { h: Math.floor(minutes / 60), min: minutes % 60 })
}

/** How long something will still need. Nobody can know it exactly, so it is rounded. The terminal says the same. */
export function left(value: number): string {
  if (value < 60) return t('left.little')
  const minutes = Math.round(value / 60)
  if (minutes < 60) return t('left.minutes', { min: minutes })
  const fives = Math.round(minutes / 5)
  const [h, min] = [Math.floor(fives / 12), 5 * (fives % 12)]
  return min ? t('left.hours', { h, min }) : t('left.hour', { h })
}

const day = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const hour = new Intl.DateTimeFormat(undefined, { timeStyle: 'short' })

/** Only the time for today, in the way of this computer. */
export function when(moment: string | number): string {
  const date = new Date(moment)
  return (date.toDateString() === new Date().toDateString() ? hour : day).format(date)
}

/** "77.9 MB" */
export function size(bytes: number): string {
  const units = ['B', 'kB', 'MB', 'GB', 'TB']
  let [value, unit] = [bytes, 0]
  while (value >= 999.5 && unit < units.length - 1) [value, unit] = [value / 1000, unit + 1]
  return `${value >= 100 || unit === 0 ? Math.round(value) : value.toPrecision(value >= 10 ? 3 : 2)} ${units[unit]}`
}
