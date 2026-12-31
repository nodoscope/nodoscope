// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type { NodeChanged, RunInfo } from '../api/contracts.gen'
import { toWorkflow } from '../graph/convert'
import { CATALOG, CHAIN, graphOf } from '../graph/testing'
import { useFlow } from './flow'
import { listedNodes, loadItems, neighbour, useItems, watchFailed, watchSome, watchWarned } from './items'
import { useLibrary } from './library'
import { draw, useScreen, watch } from './screen'
import { useStatus } from './status'

const light = (node: string, total: number): NodeChanged => ({
  type: 'node',
  node,
  state: 'cached',
  done: total,
  total,
  cached: 0,
  failed: 0,
  skipped: 0,
  warned: 0,
  share: 0,
  left: null,
  text: '',
  missing: [],
})
const lights = (total: number) => ({ load_images: light('load_images', total), threshold: light('threshold', total) })
const info = (only: string[] | null): RunInfo => ({
  id: '1',
  name: '',
  state: 'done',
  created: '1',
  seconds: 1,
  only,
  saved: null,
  message: '',
  quiet: false,
})

let asked: string[]

beforeEach(() => {
  asked = []
  vi.stubGlobal('fetch', (url: string) => {
    asked.push(url)
    const warnings = { a: ['threshold'], b: ['load_images'], c: ['threshold', 'load_images'] }
    const all = { keys: ['a', 'b', 'c'], states: ['cached', 'failed', 'failed'], warnings }
    const one = { keys: ['b'], states: ['done'], warnings: {} }
    return Promise.resolve(Response.json(url.includes('/look/') ? all : one))
  })
  useFlow.getState().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
  useScreen.setState({ watched: null })
  useItems.setState(useItems.getInitialState(), true)
  const check = {
    id: 'look',
    at: 9,
    signatures: {},
    lights: lights(3),
    problems: [],
    samples: [],
    models: [],
    computers: [],
    programs: [],
  }
  useStatus.setState({ ...useStatus.getInitialState(), check, item: 'b' }, true)
})

afterEach(() => vi.unstubAllGlobals())

test('the images are those of the first node that has several, or of the watched one', async () => {
  expect(listedNodes()[0]).toBe('load_images')
  useScreen.setState({ watched: 'threshold' })
  expect(listedNodes()[0]).toBe('threshold')
  useScreen.setState({ watched: 'measure_objects' }) // one table for all of them
  expect(listedNodes()[0]).toBe('load_images')
  await loadItems()
  expect(useItems.getState()).toMatchObject({ node: 'load_images', keys: ['a', 'b', 'c'] })
  neighbour(1)
  expect(useStatus.getState().item).toBe('c')
  neighbour(1) // there is no other one
  expect(useStatus.getState().item).toBe('c')
})

test('someone who draws goes through the images to draw on, also before the node knows any', () => {
  const graph = graphOf(
    ['load', 'threshold', 'count'],
    [
      ['load_images.image', 'threshold.image'],
      ['load_images.image', 'count_by_hand.image'],
    ],
  )
  useLibrary.setState({ catalog: CATALOG, ready: true })
  useFlow.getState().open({ workflow: toWorkflow(graph), path: null, folder: null })
  const some = { ...lights(3), count_by_hand: light('count_by_hand', 2) } // of three images, two are counted
  const check = {
    id: 'look',
    at: 9,
    signatures: {},
    lights: some,
    problems: [],
    samples: [],
    models: [],
    computers: [],
    programs: [],
  }
  useStatus.setState({ check })
  watch('count_by_hand')
  expect(listedNodes()[0]).toBe('count_by_hand')
  draw('count_by_hand')
  expect(listedNodes()[0]).toBe('load_images')
  watch('threshold') // to look at another node is the end of it
  expect(useScreen.getState().drawing).toBe(false)
  expect(listedNodes()[0]).toBe('threshold')
})

describe('photos that were left out', () => {
  let left: string[]
  const keys = async () => {
    await loadItems()
    return useItems.getState().keys
  }

  beforeEach(() => {
    const graph = graphOf(
      ['load', 'leave', 'threshold', 'count'],
      [
        ['load_images.image', 'leave_out_overlap.photos'],
        ['leave_out_overlap.image', 'threshold.image'],
        ['leave_out_overlap.image', 'count_by_hand.image'],
      ],
    )
    left = ['a', 'c']
    vi.stubGlobal('fetch', (url: string) => {
      const keys = url.includes('load_images') ? ['a', 'b', 'c', 'd'] : left
      return Promise.resolve(Response.json({ keys, states: keys.map(() => 'cached'), warnings: {} }))
    })
    useLibrary.setState({ catalog: CATALOG, ready: true })
    useFlow.getState().open({ workflow: toWorkflow(graph), path: null, folder: null })
    const all = [
      light('load_images', 4),
      light('leave_out_overlap', 1),
      light('threshold', 2),
      light('count_by_hand', 1),
    ]
    const some = Object.fromEntries(all.map((each) => [each.node, each]))
    const check = {
      id: 'look',
      at: 9,
      signatures: {},
      lights: some,
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
    }
    useStatus.setState({ check, item: 'a' })
  })

  test('are not among those that the user goes through', async () => {
    expect(await keys()).toEqual(['a', 'c'])
    neighbour(1)
    expect(useStatus.getState().item).toBe('c')
    watch('load_images') // there are all of them
    expect(await keys()).toEqual(['a', 'b', 'c', 'd'])
  })

  test('can still be looked at', async () => {
    useStatus.setState({ item: 'b' })
    expect(await keys()).toEqual(['a', 'b', 'c', 'd'])
    watch('threshold') // it has nothing for this one, and the way to those that it has is short
    expect(await keys()).toEqual(['a', 'c'])
    neighbour(1)
    expect(useStatus.getState().item).toBe('a')
    useStatus.setState({ item: 'b' })
    await watchSome('leave_out_overlap')
    expect(useStatus.getState().item).toBe('a')
  })

  test('are not among those to draw on, even if only one is left', async () => {
    draw('count_by_hand')
    expect(await keys()).toEqual(['a', 'c'])
    left = ['a']
    expect(await keys()).toEqual(['a'])
  })
})

test('a run of one image knows nothing about the others, so their list stays', async () => {
  await loadItems()
  const signatures = { load_images: 'x', threshold: 'y' }
  for (const ended of [null, 10]) {
    const run = { info: info(['b']), opened: 0, signatures, lights: lights(1), n: 1, ended }
    useStatus.setState({ now: signatures, run })
    expect(listedNodes()[0]).toBe('load_images')
    await loadItems()
    expect(useItems.getState().keys).toEqual(['a', 'b', 'c'])
  }
  expect(asked.filter((url) => !url.includes('/look/'))).toEqual([])
})

test('a run that has just begun does not know them yet, and a muted node has none', async () => {
  const signatures = { load_images: 'x', threshold: 'y' }
  const began = { ...light('load_images', 0), state: 'waiting' as const, total: null }
  const run = { info: info(null), opened: 0, signatures, lights: { load_images: began }, n: 1, ended: null }
  useStatus.setState({ now: signatures, run })
  await loadItems()
  expect(useItems.getState().keys).toEqual(['a', 'b', 'c'])

  const check = {
    id: 'look',
    at: 99,
    opened: 0,
    signatures,
    lights: { threshold: light('threshold', 3) },
    problems: [],
    samples: [],
    models: [],
    computers: [],
    programs: [],
  }
  useStatus.setState({ run: { ...run, lights: lights(3), ended: 10 }, check })
  expect(listedNodes()[0]).toBe('threshold')
})

test('the user is led to the first image that failed', async () => {
  useStatus.setState({ item: 'a' })
  await watchFailed('load_images')
  expect(useStatus.getState().item).toBe('b')
})

test('and to the first one about which this node says a warning, not another one', async () => {
  useStatus.setState({ item: 'c' })
  await watchWarned('load_images')
  expect(useStatus.getState().item).toBe('b')
  await watchWarned('threshold')
  expect(useStatus.getState().item).toBe('a')
})
