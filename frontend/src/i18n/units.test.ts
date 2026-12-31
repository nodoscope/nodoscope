import { describe, expect, test } from 'vitest'
import type { Column, Raster } from '../api/contracts.gen'
import {
  countOf,
  nameOf,
  nameWithUnit,
  pixelText,
  rasterText,
  shareText,
  unitText,
  valueText,
  valueWithUnit,
} from './units'

const column = (name: string, unit: string | null = null, label = ''): Column => ({ name, unit, label, kind: 'number' })

test('units are written as in a paper', () => {
  const written = { um: 'µm', um2: 'µm²', m2: 'm²', per_mm2: 'per mm²', per_ha: 'per ha', pct: '%', deg: '°', px: 'px' }
  for (const [unit, text] of Object.entries(written)) expect(unitText(unit)).toBe(text)
  expect(unitText('co2')).toBe('co2') // not an area
})

test('small shares need another digit', () => {
  const written = {
    0: '0 %',
    0.0004: '< 0.1 %',
    0.0006: '0.1 %',
    0.041: '4.1 %',
    0.0996: '10 %',
    0.618: '62 %',
    1: '100 %',
  }
  for (const [share, text] of Object.entries(written)) expect(shareText(Number(share))).toBe(text)
})

test('names lose their unit and their underscores', () => {
  expect(nameOf(column('area_um2', 'um2'))).toBe('Area')
  expect(nameOf(column('density_per_mm2', 'per_mm2'))).toBe('Density')
  expect(nameOf(column('mean_dapi'))).toBe('Mean dapi')
  expect(nameOf(column('x', 'px'))).toBe('x') // its unit isn't part of the name
  expect(nameOf(column('n', null, 'Number of plants'))).toBe('Number of plants')
  expect([nameOf(column('rmse')), nameOf(column('r2'))]).toEqual(['RMSE', 'R²'])
  expect(nameWithUnit(column('area_um2', 'um2'))).toBe('Area (µm²)')
  expect(nameWithUnit(column('roundness'))).toBe('Roundness')
})

test('values', () => {
  expect(valueText(null)).toBe('') // unknown, and not zero
  expect(valueText(0)).toBe('0')
  expect(valueText(1234.5678)).toBe('1,235')
  expect(valueText(true)).toBe('yes')
  expect(valueWithUnit(12.5, column('area_um2', 'um2'))).toBe('12.5 µm²')
  expect(valueWithUnit(12.5, column('angle_deg', 'deg'))).toBe('12.5°')
  expect(valueWithUnit(null, column('area_um2', 'um2'))).toBe('')
})

describe('an image in words', () => {
  const raster: Raster = {
    width: 696,
    height: 520,
    bands: 1,
    dtype: 'uint16',
    band_names: [],
    pixel_size: { x: 0.65e-6, y: 0.65e-6, unit: 'um' },
    crs: null,
    transform: null,
    mask_band: null,
    nodata: null,
    valid_pixels: null,
    objects: null,
    classes: [],
  }

  test('labels and tables say how many there are', () => {
    const rows = { count: 1, columns: [], raster }
    expect(countOf({ type: 'Labels', rows: null, raster: { ...raster, objects: 156 } })).toBe('156 objects')
    expect(countOf({ type: 'Labels', rows: null, raster: { ...raster, objects: 0 } })).toBe('0 objects')
    expect(countOf({ type: 'Labels', rows: null, raster })).toBe(null) // the node didn't say it
    expect(countOf({ type: 'Objects', rows, raster: null })).toBe('1 object')
    expect(countOf({ type: 'Regions', rows, raster: null })).toBe('1 region')
    expect(countOf({ type: 'Table', rows, raster: null })).toBe('1 row')
  })

  test('with its pixel size', () => {
    expect(rasterText(raster, true)).toBe('696 × 520 px · 16 bit · 0.65 µm per pixel')
    expect(rasterText(raster, false)).toBe('696 × 520 px · 0.65 µm per pixel')
    expect(pixelText({ x: 0.02, y: 0.025, unit: 'cm' })).toBe('2 × 2.5 cm')
    expect(pixelText({ x: 0.013186, y: 0.013174, unit: 'm' })).toBe('1.318 cm') // of a map from drone photos
    const written = { 0.0159243: '1.592 cm', 0.3: '0.3 m', 0.1: '0.1 m', 0.004: '4 mm', 10: '10 m' }
    for (const [x, text] of Object.entries(written)) expect(pixelText({ x: +x, y: +x, unit: 'm' })).toBe(text)
  })

  test('an unknown pixel size is never hidden', () => {
    expect(rasterText({ ...raster, dtype: 'float32', bands: 4, pixel_size: null }, true)).toBe(
      '696 × 520 px · 32 bit, with decimals · 4 channels · pixel size unknown',
    )
  })
})
