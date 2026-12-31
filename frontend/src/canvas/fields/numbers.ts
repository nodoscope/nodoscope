/** null: empty. undefined: not a number. Many people write 0,5 instead of 0.5. */
export function parseNumber(text: string): number | null | undefined {
  const plain = text.trim().replace('−', '-').replace(',', '.')
  if (!plain) return null
  return /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(plain) ? Number(plain) : undefined
}

/** Without the digits that only come from how computers store numbers: 0.30000000000000004 */
export const showNumber = (value: number): string => String(Number(value.toPrecision(12)))

export type Limits = { min: number | null; max: number | null; step: number | null; whole: boolean }

export function within(value: number, { min, max, whole }: Limits): number {
  const near = whole ? Math.round(value) : value
  return Math.min(max ?? Number.POSITIVE_INFINITY, Math.max(min ?? Number.NEGATIVE_INFINITY, near))
}

/** One step up or down with the arrow keys. Without a given step, it depends on the size of the number. */
export function stepped(value: number, up: boolean, times: number, limits: Limits): number {
  const usual = limits.whole ? 1 : 10 ** (Math.floor(Math.log10(Math.abs(value) || 1)) - 1)
  const step = limits.step ?? usual
  return within(Number((value + (up ? step : -step) * times).toPrecision(12)), limits)
}
