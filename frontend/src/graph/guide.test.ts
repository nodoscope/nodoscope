import { describe, expect, test } from 'vitest'
import { filesMissing, ownFiles, withFilesOf } from './files'
import { guideOf } from './guide'
import { CATALOG, graphOf } from './testing'
import { type Graph, isStep, type NoteNode, type Params } from './types'

const withNotes = (graph: Graph, ...notes: [string, number, number][]): Graph => ({
  ...graph,
  nodes: [
    ...graph.nodes,
    ...notes.map(([text, x, y], number): NoteNode => {
      return { id: `note:${number}`, type: 'note', data: { text, colour: null }, position: { x, y } }
    }),
  ],
})

const titled = (graph: Graph, titles: Record<string, string>): Graph => ({
  ...graph,
  nodes: graph.nodes.map((node) =>
    isStep(node) ? { ...node, data: { ...node.data, title: titles[node.id] ?? null } } : node,
  ),
})

const blocks = (graph: Graph) => guideOf(CATALOG, graph).flatMap((section) => section.blocks)

describe('the guide', () => {
  test('has the notes from top to bottom, and in a row from left to right', () => {
    const graph = withNotes(graphOf(['load']), ['third', 0, 90], ['second', 50, 10], ['first', 0, 10], [' \n', 0, 0])
    expect(blocks(graph)).toEqual(['first', 'second', 'third'].map((text) => ({ pieces: [{ text }] })))
  })

  test('steps with numbers belong together, whatever stands between two lists', () => {
    const graph = withNotes(graphOf(['load']), ['Begin here:\n1. One\n2) Two\n\nThen:\n4. Four\n5.5 is a number', 0, 0])
    const step = (number: number, text: string) => ({ number, pieces: [{ text }] })
    expect(blocks(graph)).toEqual([
      { pieces: [{ text: 'Begin here:' }] },
      { steps: [step(1, 'One'), step(2, 'Two')] },
      { pieces: [{ text: 'Then:' }] },
      { steps: [step(4, 'Four')] },
      { pieces: [{ text: '5.5 is a number' }] },
    ])
  })

  test('a name in quotes leads to its node, and anything else in quotes stays as it is', () => {
    const graph = titled(graphOf(['load', 'threshold', 'smooth']), { threshold: 'Leaves', smooth: 'Threshold' })
    const text = 'In “leaves” and "Threshold", set "Objects". "Load images"'
    expect(blocks(withNotes(graph, [text, 0, 0]))).toEqual([
      {
        pieces: [
          { text: 'In ' },
          { text: 'leaves', node: 'threshold' },
          { text: ' and ' },
          { text: 'Threshold', node: 'smooth' }, // the name that somebody gave to a node counts first
          { text: ', set ' },
          { text: '"Objects"' },
          { text: '. ' },
          { text: 'Load images', node: 'load_images' },
        ],
      },
    ])
  })

  test('of two nodes with the same name, the first one is meant', () => {
    const graph = withNotes(graphOf(['load', 'smooth', 'smooth']), ['"Smooth"', 0, 0])
    expect(blocks(graph)).toEqual([{ pieces: [{ text: 'Smooth', node: 'smooth' }] }])
  })
})

describe('the files of a workflow', () => {
  const having = (graph: Graph, params: Record<string, Params>, mode: 'run' | 'mute' = 'run'): Graph => ({
    ...graph,
    nodes: graph.nodes.map((node) =>
      isStep(node) ? { ...node, data: { ...node.data, mode, params: params[node.id] ?? {} } } : node,
    ),
  })
  const two = graphOf(['load', 'threshold', 'load'])

  test('are missing where nothing is chosen, unless the node is muted', () => {
    expect(filesMissing(CATALOG, two).map(({ node }) => node)).toEqual(['load_images', 'load_images_2'])
    expect(filesMissing(CATALOG, having(two, { load_images: { source: 'a.png' } }))).toEqual([
      { node: 'load_images_2', port: 'source' },
    ])
    expect(filesMissing(CATALOG, having(two, {}, 'mute'))).toEqual([])
  })

  test('are those of the user if they are no samples', () => {
    const some = { load_images: { source: 'sample:nuclei-5/images' }, load_images_2: { source: ['C:/a.png', 'b.png'] } }
    expect(ownFiles(CATALOG, having(two, some))).toEqual([
      { node: 'load_images_2', port: 'source', value: ['C:/a.png', 'b.png'] },
    ])
    expect(ownFiles(CATALOG, having(two, { load_images: { source: ['sample:x/a.png'] } }))).toEqual([])
  })

  test('move to another workflow, to the nodes there that wait for some', () => {
    const mine = having(two, { load_images: { source: 'photos' }, load_images_2: { source: 'more' } })
    const moved = withFilesOf(CATALOG, mine, graphOf(['threshold', 'load']))
    expect(moved.nodes.filter(isStep).map(({ data }) => data.params)).toEqual([{}, { source: 'photos' }])
    expect(withFilesOf(CATALOG, mine, graphOf(['threshold']))).toEqual(graphOf(['threshold']))
  })
})
