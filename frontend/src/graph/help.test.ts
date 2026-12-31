import { readFileSync } from 'node:fs'
import { describe, expect, test } from 'vitest'
import { toCatalog } from './catalog'
import { helpOf, wordsOf } from './help'
import { CATALOG, INFOS } from './testing'

const read = (help: string) => helpOf(CATALOG, { ...INFOS.threshold, help })

describe('the help of a node', () => {
  test('has paragraphs, however the author has broken the lines', () => {
    expect(read('Separate objects\nfrom the background.\n\nAn empty image\n  too.')).toEqual([
      { words: [{ text: 'Separate objects from the background.' }] },
      { words: [{ text: 'An empty image too.' }] },
    ])
  })

  test('has points, with or without words before them', () => {
    const points = [[{ text: 'area', strong: true }, { text: ': of the whole region' }], [{ text: 'data' }]]
    expect(read('- **area**: of the\n  whole region\n- data')).toEqual([{ points }])
    expect(read('Columns:\n- **area**: of the whole region\n- data\n\nMore.')).toEqual([
      { words: [{ text: 'Columns:' }] },
      { points },
      { words: [{ text: 'More.' }] },
    ])
  })

  test('leads to other nodes, once to each, and never to itself', () => {
    expect(read('Use Load images, then Smooth. Load images again, and Threshold.')).toEqual([
      {
        words: [
          { text: 'Use ' },
          { text: 'Load images', type: 'core.load_images' },
          { text: ', then ' },
          { text: 'Smooth', type: 'core.smooth' },
          { text: '. ' },
          { text: 'Load images' },
          { text: ' again, and Threshold.' },
        ],
      },
    ])
  })

  test('leads to the same nodes as the documentation', () => {
    const read = (path: string) => JSON.parse(readFileSync(new URL(`../../../${path}`, import.meta.url), 'utf-8'))
    const { nodes } = read('packages/nodoscope/src/nodoscope/core_nodes/nodes.json')
    const catalog = toCatalog({ ...CATALOG, nodes })
    for (const { text, names } of read('tests/shared/names.json').texts) {
      const found = wordsOf(catalog, { ...INFOS.threshold, id: 'none' }, text).filter(({ type }) => type)
      expect(found.map((words) => words.text)).toEqual(names)
    }
  })
})
