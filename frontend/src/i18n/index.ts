import en from './en.json'

export type TextKey = keyof typeof en
/** Texts that depend on a number come in two forms: "count.objects.one" and "count.objects.other". */
export type CountKey<Key = TextKey> = Key extends `${infer Base}.other` ? Base : never

type Values = Record<string, string | number>

const LANGUAGE = 'en'
const plural = new Intl.PluralRules(LANGUAGE)
const format = new Intl.NumberFormat(LANGUAGE, { maximumSignificantDigits: 4 })
const whole = new Intl.NumberFormat(LANGUAGE)

/** Every word the user sees comes from en.json, so a translation is one more file. {name} marks a value. */
export function t(key: TextKey, values: Values = {}): string {
  return en[key].replace(/\{(\w+)\}/g, (all, name: string) => {
    const value = values[name]
    return typeof value === 'number' ? show(value) : (value ?? all)
  })
}

/** "1 object", "2 objects" */
export function count(key: CountKey, n: number, values: Values = {}): string {
  return t(`${key}.${plural.select(n) === 'one' ? 'one' : 'other'}`, { n, ...values })
}

/** A number for people: 12,345 or 0.6512 */
export const show = (value: number): string => (Number.isInteger(value) ? whole : format).format(value)
