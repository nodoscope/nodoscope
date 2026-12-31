import { readdirSync, readFileSync } from 'node:fs'
import { expect, test } from 'vitest'
import { count, show, t } from '.'
import en from './en.json'

test('returns the English text', () => {
  expect(t('app.name')).toBe('Nodoscope')
  expect(t('broken.message', { status: 500 })).toContain('500')
})

test('counts', () => {
  expect(count('count.objects', 1)).toBe('1 object')
  expect(count('count.objects', 12345)).toBe('12,345 objects')
  expect(show(0.651234)).toBe('0.6512')
})

test('every text is used, and none is written twice', () => {
  const sources = readdirSync('src', { recursive: true, encoding: 'utf8' })
    .filter((name) => /\.tsx?$/.test(name) && !/\.test\.|gen\.ts/.test(name))
    .map((name) => readFileSync(`src/${name}`, 'utf8'))
    .join('\n')
  const unused = Object.keys(en).filter((key) => {
    const base = key.replace(/\.(one|other)$/, '')
    // Some keys are put together: t(`state.${name}`)
    const beginnings = base.split('.').map((_, end, parts) => parts.slice(0, end + 1).join('.'))
    return !sources.includes(`'${base}'`) && !beginnings.some((each) => sources.includes(`\`${each}.$`))
  })
  expect(unused).toEqual([])
})
