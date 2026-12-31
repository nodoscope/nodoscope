import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type {
  Event,
  ItemResult,
  ItemView,
  NodeChanged,
  NodeState,
  RunInfo,
  RunView,
  SampleInfo,
} from '../api/contracts.gen'
import { toWorkflow } from '../graph/convert'
import { add, newStep, setParam, setText } from '../graph/edit'
import { CATALOG, CHAIN, INFOS } from '../graph/testing'
import { doing } from './doing'
import { useFlow } from './flow'
import { useLibrary } from './library'
import {
  check,
  forgetResults,
  getSample,
  isBusy,
  justEnded,
  lightOf,
  loadSamples,
  receive,
  run,
  showItem,
  useStatus,
  watchFlow,
  watchItem,
} from './status'

// The server is a function here. `answers` says what it knows at the moment.

const light = (node: string, state: NodeState, more: Partial<NodeChanged> = {}): NodeChanged => ({
  type: 'node',
  node,
  state,
  done: 0,
  total: 2,
  cached: 0,
  failed: 0,
  skipped: 0,
  warned: 0,
  share: 0,
  left: null,
  text: '',
  missing: [],
  ...more,
})
const NODES = ['load_images', 'threshold', 'measure_objects']
const all = (state: NodeState) => NODES.map((node) => light(node, state))
const info = (id: string, state: RunInfo['state'] = 'running'): RunInfo => ({
  id,
  name: '',
  state,
  created: id,
  seconds: null,
  only: null,
  saved: null,
  message: '',
  quiet: false,
})
const item = (state: NodeState, id: string, key = 'a') => ({
  key,
  state,
  message: '',
  hint: '',
  log: '',
  because: null,
  said: [],
  outputs: { image: [{ key, id, type: 'Image' as const, name: key, raster: null, rows: null, together: null }] },
  older: null,
})
/** There is no result now. `older`: what was there before */
const without = (state: NodeState, older?: ItemResult): ItemResult => ({
  ...item(state, '', older?.key),
  outputs: {},
  older: older ? { outputs: older.outputs } : null,
})

let answers: Record<string, unknown>
let asked: { path: string; body: Record<string, unknown> | null }[]
let ending: () => void

function answer(url: string, options?: { body?: string }) {
  const [path = '', query] = url.split('?')
  asked.push({ path: url, body: options?.body ? JSON.parse(options.body) : null })
  const found = answers[path]
  if (!found) return Promise.resolve(Response.json({ message: `no ${path}`, hint: '', code: 'gone' }, { status: 404 }))
  const key = new URLSearchParams(query).get('key')
  return Promise.resolve(Response.json(typeof found === 'function' ? found(key) : found))
}

/** Answers that are still on their way */
const held: (() => void)[] = []

/** From now on, answers to these questions wait until the returned function is called, once for each. */
function hold(start: string): () => Promise<unknown> {
  vi.stubGlobal('fetch', (url: string, options?: { body?: string }) => {
    const reply = answer(url, options)
    return url.startsWith(start) ? new Promise((arrive) => held.push(() => arrive(reply))) : reply
  })
  return () => {
    held.shift()?.()
    return vi.advanceTimersByTimeAsync(0)
  }
}

const times = (start: string) => asked.filter(({ path }) => path.startsWith(start)).length
/** The last question of this kind */
const sent = (path: string) => asked.filter((each) => each.path === path && each.body).at(-1)?.body
const states = () => NODES.map((node) => lightOf(useStatus.getState(), node)?.state)
const adjust = (value: number) =>
  useFlow.getState().edit((graph) => setParam(graph, 'threshold', INFOS.threshold, 'adjust', value))
const happened = (id: string, n: number, event: Event['event']) =>
  receive({ type: 'event', event: { run: id, n, at: '', event } })

async function watched(key: string) {
  watchItem(key)
  await vi.advanceTimersByTimeAsync(0)
}

beforeEach(async () => {
  vi.useFakeTimers()
  sessionStorage.clear()
  asked = []
  answers = {
    '/api/check': {
      results: 'look',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes: all('stale'),
    },
    '/api/results/look/item': { key: 'a', nodes: {} } satisfies ItemView,
  }
  vi.stubGlobal('fetch', vi.fn(answer))
  useStatus.setState(useStatus.getInitialState(), true)
  useFlow.getState().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
  ending = watchFlow()
  await vi.advanceTimersByTimeAsync(300)
})

afterEach(async () => {
  ending()
  vi.unstubAllGlobals()
  for (const arrive of held.splice(0)) arrive() // the page asks one question at a time, also in the next test
  await vi.advanceTimersByTimeAsync(0)
})

describe('checks', () => {
  test('follow a change after a short pause', async () => {
    expect(times('/api/check')).toBe(1)
    expect(states()).toEqual(['stale', 'stale', 'stale'])
    for (const value of [0.9, 0.8, 0.7]) {
      adjust(value)
      await vi.advanceTimersByTimeAsync(100)
    }
    await vi.advanceTimersByTimeAsync(300)
    expect(times('/api/check')).toBe(2)
    expect(JSON.stringify(asked.at(-2)?.body)).toContain('"adjust":0.7')
  })

  test("don't follow a move or another name of the workflow", async () => {
    useFlow.getState().edit((graph) => ({
      ...graph,
      name: 'Other',
      nodes: graph.nodes.map((node) => ({ ...node, position: { x: 1, y: 1 } })),
    }))
    await vi.advanceTimersByTimeAsync(1000)
    expect(times('/api/check')).toBe(1)
    useFlow.getState().edit((graph) => setText(graph, 'threshold', 'Nuclei')) // messages contain the title
    await vi.advanceTimersByTimeAsync(1000)
    expect(times('/api/check')).toBe(2)
  })

  test('follow the name of a workflow that writes a report', async () => {
    const nodes = [...all('cached'), light('report', 'cached')]
    answers['/api/check'] = {
      results: 'look',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes,
    }
    const now = () => [...NODES, 'report'].map((node) => lightOf(useStatus.getState(), node)?.state)
    useFlow.getState().edit((graph) => add(graph, [newStep(graph, INFOS.report, { x: 0, y: 0 })]))
    await vi.advanceTimersByTimeAsync(1000)
    expect(times('/api/check')).toBe(2)
    // Until the page knows the nodes, it can't know that the name matters. Then it asks once more.
    useLibrary.setState({ catalog: CATALOG, ready: true })
    await vi.advanceTimersByTimeAsync(1000)
    expect([times('/api/check'), now()]).toEqual([3, Array(4).fill('cached')])
    useFlow.getState().edit((graph) => ({ ...graph, name: 'Nuclei' }))
    expect(now()).toEqual(['cached', 'cached', 'cached', 'stale'])
    await vi.advanceTimersByTimeAsync(1000)
    expect([times('/api/check'), now()]).toEqual([4, Array(4).fill('cached')])
    useLibrary.setState(useLibrary.getInitialState(), true)
  })

  test('are doubted as soon as something changes', async () => {
    const shown = () => NODES.map((node) => useStatus.getState().shown[node]?.fresh)
    answers['/api/check'] = {
      results: 'look',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes: all('cached'),
    }
    const nodes = Object.fromEntries(NODES.map((node) => [node, item('cached', node)]))
    answers['/api/results/look/item'] = { key: 'a', nodes }
    adjust(0.9)
    await vi.advanceTimersByTimeAsync(300)
    expect([states(), shown()]).toEqual([Array(3).fill('cached'), Array(3).fill(true)])
    adjust(0.8)
    expect([states(), shown()]).toEqual([
      ['cached', 'stale', 'stale'],
      [true, false, false],
    ])
    useFlow.getState().undo()
    expect(states()).toEqual(['cached', 'cached', 'cached'])
    await vi.advanceTimersByTimeAsync(300)
    expect(shown()).toEqual([true, true, true])
  })

  test('show the older results of every item until there are newer ones', async () => {
    const [one, two] = [item('cached', 'one', 'a'), item('cached', 'two', 'b')]
    answers['/api/check'] = {
      results: 'look 2',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes: all('stale'),
    }
    answers['/api/results/look 2/item'] = { key: 'a', nodes: { threshold: without('stale', one) } }
    adjust(0.9)
    await vi.advanceTimersByTimeAsync(300)
    expect(sent('/api/check')?.after).toEqual(['look'])
    const { shown, from } = useStatus.getState()
    expect(shown.threshold).toMatchObject({ state: 'stale', fresh: false, outputs: one.outputs })
    expect(from.threshold).toBe('look 2') // where it can be downloaded
    answers['/api/results/look 2/item'] = { key: 'b', nodes: { threshold: without('stale', two) } }
    await watched('b')
    expect(useStatus.getState().shown.threshold).toMatchObject({ fresh: false, outputs: two.outputs })
  })

  test('go on from the last one after a reload, but not with another workflow', async () => {
    const reload = async (again: () => void) => {
      ending()
      useStatus.setState(useStatus.getInitialState(), true)
      again()
      ending = watchFlow()
      await vi.advanceTimersByTimeAsync(300)
      return sent('/api/check')?.after
    }
    const open = () => useFlow.getState().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
    expect(await reload(open)).toEqual(['look'])
    forgetResults()
    open()
    adjust(0.9)
    await vi.advanceTimersByTimeAsync(300)
    expect(sent('/api/check')?.after).toEqual([])
    expect(await reload(open)).toEqual(['look'])
    expect(
      await reload(() => {
        forgetResults()
        open()
      }),
    ).toEqual([])
  })

  test('say what is wrong with the check itself', async () => {
    delete answers['/api/check']
    adjust(0.5)
    await vi.advanceTimersByTimeAsync(300)
    expect(useStatus.getState().trouble?.message).toBe('no /api/check')
    expect(states()).toEqual(['stale', 'stale', 'stale'])
  })
})

describe('a run of this page', () => {
  beforeEach(async () => {
    answers['/api/runs'] = info('1', 'queued')
    answers['/api/runs/1'] = { info: info('1', 'queued'), nodes: [], n: 0 } satisfies RunView
    await run()
    receive({ type: 'runs', runs: [info('1')] })
    happened('1', 1, { type: 'run_started', nodes: NODES })
    await vi.advanceTimersByTimeAsync(0)
  })

  test('lights the nodes', async () => {
    expect(states()).toEqual(['waiting', 'waiting', 'waiting'])
    happened('1', 2, light('load_images', 'done', { done: 2 }))
    happened('1', 3, light('threshold', 'running'))
    expect(states()).toEqual(['done', 'running', 'waiting'])
    happened('1', 2, light('load_images', 'running')) // told twice, after the connection was lost
    expect(states()[0]).toBe('done')
  })

  test('says what a long step is at, until it is over', () => {
    const step = (text: string) => ({ type: 'progress' as const, node: 'threshold', key: 'a', done: 1, total: 4, text })
    const said = (state: NodeState, more: Partial<NodeChanged> = {}) =>
      doing(light('threshold', state, { total: 1, ...more }), useStatus.getState().doing.threshold)
    happened('1', 2, step('Reading'))
    happened('1', 3, step('Cutting'))
    expect(said('running')).toEqual(['Cutting'])
    expect(said('running', { left: 482 })).toEqual(['Cutting', 'about 8 min left'])
    expect(said('running', { left: 20, total: 5 })).toEqual(['less than a minute left'])
    expect(said('done')).toEqual([])
    happened('1', 4, { type: 'run_finished', state: 'done', seconds: 1 })
    expect(said('running')).toEqual([])
  })

  test('says nothing about nodes that were changed since', () => {
    happened('1', 2, light('load_images', 'done'))
    happened('1', 3, light('threshold', 'running'))
    adjust(0.5)
    expect(states()).toEqual(['done', 'stale', 'stale'])
    useFlow.getState().undo()
    expect(states()).toEqual(['done', 'running', 'waiting'])
  })

  test('gives way to the check when it is over', async () => {
    happened('1', 2, light('load_images', 'done'))
    happened('1', 3, light('threshold', 'failed', { text: 'Why' }))
    answers['/api/check'] = {
      results: 'look',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes: [light('load_images', 'cached'), light('threshold', 'failed'), light('measure_objects', 'skipped')],
    }
    happened('1', 5, { type: 'run_finished', state: 'failed', seconds: 1 })
    expect(states()).toEqual(['done', 'failed', 'stale']) // no flicker before the check has answered
    await vi.advanceTimersByTimeAsync(0)
    expect(states()).toEqual(['cached', 'failed', 'skipped'])
  })

  test('remembers what the user gave up, for later runs and checks too', async () => {
    expect(sent('/api/runs')?.continue_without).toEqual([])
    await run({ without: ['b'] })
    expect(sent('/api/runs')?.continue_without).toEqual(['b'])
    await run({ without: ['b', 'c'] })
    expect(sent('/api/runs')?.continue_without).toEqual(['b', 'c'])
    adjust(0.5)
    await vi.advanceTimersByTimeAsync(300)
    expect(sent('/api/check')?.continue_without).toEqual(['b', 'c'])
  })

  test('leaves its results for comparison if the workflow is changed while it works', async () => {
    const compared = async (change: () => void) => {
      change()
      await vi.advanceTimersByTimeAsync(300)
      return sent('/api/check')?.after
    }
    expect(await compared(() => adjust(0.5))).toEqual(['1', 'look'])
    const ends: Event['event'] = { type: 'run_finished', state: 'done', seconds: 1 }
    expect(await compared(() => happened('1', 5, ends))).toEqual(['1', 'look'])
    expect(await compared(() => adjust(0.4))).toEqual(['look']) // the last check has seen them
  })

  test('of another workflow has nothing to compare with', async () => {
    forgetResults()
    useFlow.getState().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
    expect(states()).toEqual(['waiting', 'waiting', 'waiting']) // the same nodes with the same settings
    adjust(0.5)
    await vi.advanceTimersByTimeAsync(300)
    expect(sent('/api/check')?.after).toEqual([])
  })

  test("doesn't make a result old that the last check has found", async () => {
    answers['/api/results/look/item'] = { key: 'a', nodes: { load_images: item('cached', 'pic') } }
    answers['/api/results/1/item'] = { key: 'a', nodes: { load_images: without('waiting') } }
    happened('1', 2, light('threshold', 'running', { done: 1 }))
    await vi.advanceTimersByTimeAsync(400)
    const { load_images } = useStatus.getState().shown
    expect(load_images).toMatchObject({ state: 'waiting', fresh: true, outputs: item('cached', 'pic').outputs })
  })

  test('is checked again even if it was over before the page heard that it began', async () => {
    happened('1', 5, { type: 'run_finished', state: 'done', seconds: 1 })
    await vi.advanceTimersByTimeAsync(0)
    const checks = times('/api/check')
    const nodes = all('cached')
    answers['/api/check'] = {
      results: 'look',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes,
    }
    answers['/api/runs'] = info('2', 'queued')
    answers['/api/runs/2'] = { info: info('2', 'done'), nodes: all('done'), n: 5 } satisfies RunView
    await run()
    await vi.advanceTimersByTimeAsync(0)
    expect(times('/api/check')).toBe(checks + 1)
    expect(states()).toEqual(['cached', 'cached', 'cached'])
  })

  test('says once that it has ended, also if that was before the page heard that it began', async () => {
    const ended: string[] = []
    const stop = useStatus.subscribe((now, old) => {
      const last = justEnded(now, old)
      if (last) ended.push(last.info.id)
    })
    happened('1', 5, { type: 'run_finished', state: 'done', seconds: 1 })
    receive({ type: 'runs', runs: [info('1', 'done')] })
    expect(ended).toEqual(['1'])

    answers['/api/runs'] = info('2', 'queued')
    answers['/api/runs/2'] = { info: info('2', 'done'), nodes: all('done'), n: 5 } satisfies RunView
    await run()
    await vi.advanceTimersByTimeAsync(0)
    expect(ended).toEqual(['1', '2'])

    // The page was loaded again after it had ended.
    sessionStorage.setItem('nodoscope.runs', JSON.stringify({ 3: {} }))
    const current = { info: info('3', 'done'), nodes: all('done'), n: 5 }
    receive({ type: 'hello', version: '1', pictures: 'x', runs: [info('3', 'done')], current })
    expect(useStatus.getState().run?.info.id).toBe('3')
    expect(ended).toEqual(['1', '2'])
    stop()
  })

  test('misses nothing that happened while the page waited for its name', async () => {
    happened('1', 5, { type: 'run_finished', state: 'done', seconds: 1 })
    answers['/api/check'] = {
      results: 'look',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes: all('cached'),
    }
    answers['/api/runs'] = info('2', 'queued')
    answers['/api/runs/2'] = () => {
      // The answer is on its way when the rest of the run happens.
      happened('2', 3, light('load_images', 'done', { done: 2 }))
      happened('2', 4, light('threshold', 'running'))
      return { info: info('2'), nodes: all('waiting'), n: 2 } satisfies RunView
    }
    await run()
    await vi.advanceTimersByTimeAsync(0)
    expect(states()).toEqual(['done', 'running', 'waiting'])

    answers['/api/runs'] = info('3', 'queued')
    answers['/api/runs/3'] = () => {
      happened('3', 9, { type: 'run_finished', state: 'done', seconds: 0.1 })
      return { info: info('3'), nodes: all('waiting'), n: 2 } satisfies RunView
    }
    await run()
    await vi.advanceTimersByTimeAsync(0)
    expect(states()).toEqual(['cached', 'cached', 'cached'])
  })

  test('is over if the page heard that before the answer that calls it running', async () => {
    happened('1', 5, { type: 'run_finished', state: 'done', seconds: 1 })
    answers['/api/runs'] = info('2', 'queued')
    answers['/api/runs/2'] = () => {
      // A mistake in Nodoscope ended it, so there is no last event.
      receive({ type: 'runs', runs: [info('2', 'failed'), info('1', 'done')] })
      return { info: info('2'), nodes: all('waiting'), n: 2 } satisfies RunView
    }
    await run()
    const checks = times('/api/check')
    await vi.advanceTimersByTimeAsync(0)
    expect(useStatus.getState().run).toMatchObject({ info: { id: '2', state: 'failed' }, ended: expect.any(Number) })
    expect(times('/api/check')).toBe(checks + 1)
    expect(states()).toEqual(['stale', 'stale', 'stale'])
  })

  test('that was stopped leaves no node waiting', () => {
    happened('1', 2, light('load_images', 'running'))
    receive({ type: 'runs', runs: [info('1', 'stopped')] }) // without a last event
    expect(states()).toEqual(['stale', 'stale', 'stale'])
  })

  test('ends when the server was started again', () => {
    receive({ type: 'hello', version: '1', pictures: 'x', runs: [], current: null })
    expect(states()).toEqual(['stale', 'stale', 'stale'])
  })

  test('survives a reload of the page', () => {
    useStatus.setState({ run: null, version: null })
    expect(states()).toEqual(['stale', 'stale', 'stale'])
    const nodes = [light('load_images', 'done'), light('threshold', 'running'), light('measure_objects', 'waiting')]
    receive({
      type: 'hello',
      version: '1',
      pictures: 'x',
      runs: [info('1')],
      current: { info: info('1'), nodes, n: 7 },
    })
    expect(states()).toEqual(['done', 'running', 'waiting'])
    happened('1', 7, light('threshold', 'waiting')) // was part of the hello
    expect(states()[1]).toBe('running')
  })

  test('shows results of the watched item while it works', async () => {
    answers['/api/results/1/item'] = { key: 'a', nodes: { load_images: item('done', 'pic-a') } }
    happened('1', 2, light('load_images', 'running', { done: 1 }))
    await vi.advanceTimersByTimeAsync(400)
    expect(useStatus.getState().shown.load_images).toMatchObject({ key: 'a', fresh: true })
    const looks = times('/api/results/1/item')
    for (let n = 3; n < 13; n += 1) happened('1', n, light('load_images', 'running', { done: 2 }))
    await vi.advanceTimersByTimeAsync(400)
    expect(times('/api/results/1/item')).toBe(looks + 1)
  })
})

test('says how long the results of the watched item are still on their way', async () => {
  const { getState: now } = useStatus
  expect(now().asking).toBe(false)
  answers['/api/runs'] = info('1')
  answers['/api/runs/1'] = { info: info('1'), nodes: all('running'), n: 1 } satisfies RunView
  answers['/api/results/1/item'] = { key: 'a', nodes: {} } satisfies ItemView
  const arrive = hold('/api/results/1/item')
  await run()
  await vi.advanceTimersByTimeAsync(400)
  answers['/api/results/1/item'] = { key: 'a', nodes: { threshold: item('done', 'new') } } satisfies ItemView
  happened('1', 2, light('threshold', 'done', { done: 2 }))
  expect([states()[1], now().asking, now().shown.threshold]).toEqual(['done', true, undefined])
  await vi.advanceTimersByTimeAsync(400) // the next question waits for the answer to the first one
  await arrive()
  expect([now().asking, now().shown.threshold]).toEqual([true, undefined])
  await arrive()
  expect([now().asking, now().shown.threshold?.fresh]).toEqual([false, true])
  happened('1', 3, light('threshold', 'done', { done: 2 }))
  expect(now().asking).toBe(true) // from the beginning of the pause between two questions
  answers = {} // the server was started again
  await vi.advanceTimersByTimeAsync(400)
  await arrive()
  expect(now().asking).toBe(false)
})

describe('a workflow that is opened', () => {
  const [found, picture] = [all('cached'), item('cached', 'one')]
  const open = () => {
    forgetResults()
    useFlow.getState().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
  }
  const busy = () => NODES.map((node) => isBusy(useStatus.getState(), node))

  beforeEach(() => {
    answers['/api/check'] = {
      results: 'look',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes: found,
    }
    const nodes = Object.fromEntries(NODES.map((node) => [node, picture]))
    answers['/api/results/look/item'] = { key: 'a', nodes } satisfies ItemView
  })

  test('gets its results, also if it was on the screen before', async () => {
    const checks = times('/api/check')
    open()
    await vi.advanceTimersByTimeAsync(300)
    expect(times('/api/check')).toBe(checks + 1)
    expect(states()).toEqual(['cached', 'cached', 'cached'])
    expect(useStatus.getState().shown.threshold).toMatchObject({ fresh: true })
  })

  test('is busy until it has them, although a run of this page makes its nodes green at once', async () => {
    answers['/api/runs'] = info('1', 'queued')
    answers['/api/runs/1'] = { info: info('1', 'done'), nodes: all('done'), n: 9 } satisfies RunView
    await run()
    await vi.advanceTimersByTimeAsync(300)
    expect([states(), busy()]).toEqual([Array(3).fill('cached'), Array(3).fill(false)])
    const arrive = hold('/api/results/look/item')
    open()
    expect([states(), busy()]).toEqual([Array(3).fill('done'), Array(3).fill(true)])
    await vi.advanceTimersByTimeAsync(300)
    expect([states(), busy()]).toEqual([Array(3).fill('cached'), Array(3).fill(true)])
    await arrive()
    expect(busy()).toEqual([false, false, false])
  })

  test('is busy after a run that was over before the page heard of it, until the check has the results', async () => {
    const nodes = Object.fromEntries(NODES.map((node) => [node, without('stale')]))
    answers['/api/check'] = { ...(answers['/api/check'] as object), nodes: all('stale') }
    answers['/api/results/look/item'] = { key: 'a', nodes } satisfies ItemView
    open()
    await vi.advanceTimersByTimeAsync(300)
    expect([states(), busy()]).toEqual([Array(3).fill('stale'), Array(3).fill(false)])
    answers['/api/runs'] = info('1', 'queued')
    answers['/api/runs/1'] = { info: info('1', 'done'), nodes: all('cached'), n: 9 } satisfies RunView
    const arrive = hold('/api/check')
    await run()
    await vi.advanceTimersByTimeAsync(0)
    expect([states(), busy()]).toEqual([Array(3).fill('cached'), Array(3).fill(true)])
    const made = Object.fromEntries(NODES.map((node) => [node, picture]))
    answers['/api/results/look/item'] = { key: 'a', nodes: made } satisfies ItemView
    answers['/api/results/1/item'] = { key: 'a', nodes: made } satisfies ItemView
    await arrive()
    expect(busy()).toEqual([false, false, false])
  })

  test('gets nothing that was asked for the one before it', async () => {
    const arrive = hold('/api/results/look/item')
    open()
    await vi.advanceTimersByTimeAsync(300)
    open()
    await arrive() // and nobody has chosen an image in either of them
    expect(useStatus.getState().shown).toEqual({})
  })
})

describe('an answer that arrives late', () => {
  const picture = (id: string) => useStatus.getState().shown.threshold?.outputs.image?.[0]?.id === id
  const fresh = () => useStatus.getState().shown.threshold?.fresh

  beforeEach(() => {
    answers['/api/results/look/item'] = { key: 'a', nodes: { threshold: item('cached', 'old') } } satisfies ItemView
  })

  test('says what was true for its check, not for the one after it', async () => {
    const arrive = hold('/api/results/')
    void showItem()
    adjust(0.7)
    const older = without('stale', item('cached', 'old'))
    answers['/api/check'] = {
      results: 'newer',
      problems: [],
      samples: [],
      models: [],
      computers: [],
      programs: [],
      nodes: all('stale'),
    }
    answers['/api/results/newer/item'] = { key: 'a', nodes: { threshold: older } } satisfies ItemView
    await vi.advanceTimersByTimeAsync(300)
    expect(useStatus.getState().check?.id).toBe('newer')
    await arrive()
    expect([picture('old'), fresh()]).toEqual([true, false])
    await arrive()
    expect([picture('old'), fresh()]).toEqual([true, false])
  })

  test('says what was true for its run, not for the one after it', async () => {
    const begin = async (id: string) => {
      answers['/api/runs'] = info(id)
      answers[`/api/runs/${id}`] = { info: info(id), nodes: all('running'), n: 1 } satisfies RunView
      await run()
      await vi.advanceTimersByTimeAsync(300)
    }
    answers['/api/results/1/item'] = { key: 'a', nodes: { threshold: item('done', 'first') } } satisfies ItemView
    const arrive = hold('/api/results/1/')
    await begin('1')
    adjust(0.7)
    await begin('2')
    expect(useStatus.getState().run?.info.id).toBe('2')
    await arrive()
    expect(fresh()).not.toBe(true)
  })
})

test('after a run of one image, nodes that take all images show what they made of it', async () => {
  const whole = item('cached', 'whole', 'all') // one table for all images
  const stale = without('stale', whole)
  answers['/api/results/look/item'] = { key: 'a', nodes: { threshold: item('cached', 'one'), measure_objects: stale } }
  await watched('a')
  const only = ['a']
  answers['/api/runs'] = { ...info('1', 'queued'), only }
  answers['/api/runs/1'] = { info: { ...info('1', 'done'), only }, nodes: all('done'), n: 9 } satisfies RunView
  const part = item('done', 'part', 'all')
  answers['/api/results/1/item'] = { key: 'a', nodes: { measure_objects: part } }
  await run({ only: 'a' })
  await vi.advanceTimersByTimeAsync(400)
  const { shown } = useStatus.getState()
  expect(shown.threshold).toMatchObject({ fresh: true })
  expect(shown.threshold).not.toHaveProperty('partial')
  expect(shown.measure_objects).toMatchObject({ fresh: true, partial: 'a', outputs: part.outputs })
  expect(states()[2]).toBe('stale') // the other images are still missing

  adjust(0.7) // the next try. What the last one made stays for comparison, and stays partial
  await vi.advanceTimersByTimeAsync(300)
  const old = useStatus.getState().shown.measure_objects
  expect(old).toMatchObject({ fresh: false, partial: 'a', outputs: part.outputs })
  answers['/api/results/look/item'] = { key: 'b', nodes: { measure_objects: stale } }
  await watched('b') // it says nothing about this image
  const other = useStatus.getState().shown.measure_objects
  expect(other).toMatchObject({ fresh: false, outputs: whole.outputs })
  expect(other).not.toHaveProperty('partial')
})

test('while one image is tried, the user can look at another one', async () => {
  const two = item('cached', 'two', 'b')
  const older = { a: item('cached', 'one', 'a'), b: two }
  answers['/api/results/look/item'] = (key: 'a' | 'b' | null) =>
    ({ key: key ?? 'a', nodes: { threshold: without('stale', older[key ?? 'a']) } }) satisfies ItemView
  await watched('a')
  adjust(0.7)
  await vi.advanceTimersByTimeAsync(300)
  const only = ['a']
  answers['/api/runs'] = { ...info('1', 'queued'), only }
  answers['/api/runs/1'] = { info: { ...info('1'), only }, nodes: all('running'), n: 1 } satisfies RunView
  answers['/api/results/1/item'] = { key: 'a', nodes: { threshold: without('running') } } // it knows no other
  await run({ only: 'a' })
  await vi.advanceTimersByTimeAsync(300)
  expect(useStatus.getState().shown.threshold).toMatchObject({ state: 'running', outputs: older.a.outputs })
  await watched('b')
  const { item: now, shown } = useStatus.getState()
  expect([now, states()[1]]).toEqual(['b', 'running'])
  expect(shown.threshold).toMatchObject({ state: 'stale', fresh: false, outputs: two.outputs })
})

test('a run that has only just begun changes nothing', async () => {
  answers['/api/results/look/item'] = { key: 'b', nodes: { threshold: item('cached', 'two', 'b') } }
  await watched('b')
  answers['/api/runs'] = info('1', 'queued')
  answers['/api/runs/1'] = { info: info('1'), nodes: all('waiting'), n: 1 } satisfies RunView
  answers['/api/results/1/item'] = { key: '', nodes: {} } // it doesn't know its images yet
  await run()
  await vi.advanceTimersByTimeAsync(0)
  await showItem()
  const { item: now, shown } = useStatus.getState()
  expect(now).toBe('b')
  expect(shown.threshold).toMatchObject({ key: 'b', fresh: true })
})

test('a run of new files says which one is watched, and nobody mistakes results of the old ones for theirs', async () => {
  answers['/api/results/look/item'] = { key: 'old', nodes: { threshold: item('cached', 'one', 'old') } }
  await watched('old')
  adjust(0.7) // and the run begins before the next check
  answers['/api/runs'] = info('1', 'queued')
  answers['/api/runs/1'] = { info: info('1'), nodes: all('running'), n: 1 } satisfies RunView
  answers['/api/results/1/item'] = { key: 'new', nodes: { threshold: { ...without('running'), key: 'new' } } }
  await run()
  await vi.advanceTimersByTimeAsync(0)
  await showItem()
  const { item: now, shown } = useStatus.getState()
  expect(now).toBe('new')
  expect(shown.threshold).toMatchObject({ key: 'new', outputs: {} })
})

describe('after the user chose other images', () => {
  const other = {
    results: 'newer',
    problems: [],
    samples: [],
    models: [],
    computers: [],
    programs: [],
    nodes: all('stale'),
  }

  beforeEach(async () => {
    // Outlines that somebody drew by hand are still those of the old images, so the server knows both.
    answers['/api/results/look/item'] = { key: 'old', nodes: { threshold: item('cached', 'one', 'old') } }
    await watched('old')
    useFlow.getState().edit((graph) => setParam(graph, 'load_images', INFOS.load, 'source', 'new'))
    watchItem(null)
    await vi.advanceTimersByTimeAsync(0)
    answers['/api/results/newer/item'] = (key: string | null) => ({ key: key ?? 'new', nodes: {} }) satisfies ItemView
  })

  test('the last check has no say in which one is the first', async () => {
    // As after any other change, what was there stays in sight for now.
    expect(useStatus.getState()).toMatchObject({ item: null, shown: { threshold: { key: 'old', fresh: false } } })
    answers['/api/check'] = other
    await vi.advanceTimersByTimeAsync(300)
    expect(useStatus.getState()).toMatchObject({ item: 'new', shown: {} })
  })

  test('a run that has looked into them can say it before the next check', async () => {
    answers['/api/runs'] = info('1', 'queued')
    answers['/api/runs/1'] = { info: info('1'), nodes: [light('load_images', 'running')], n: 1 } satisfies RunView
    answers['/api/results/1/item'] = { key: '', nodes: {} } // it doesn't know them yet
    await run({ to: 'load_images', quiet: true })
    await vi.advanceTimersByTimeAsync(0)
    expect(useStatus.getState().item).toBeNull()
    answers['/api/results/1/item'] = { key: 'new', nodes: { load_images: item('done', 'pic', 'new') } }
    await showItem()
    expect(useStatus.getState()).toMatchObject({ item: 'new', shown: { load_images: { fresh: true } } })
    expect(times('/api/check')).toBe(1)
  })
})

describe('sample data', () => {
  const sample = (state: SampleInfo['state'], message = ''): SampleInfo => ({
    id: 'nuclei',
    title: 'Nuclei',
    about: '',
    page: '',
    licence: 'CC0',
    cite: '',
    bytes: 100,
    state,
    done: 0,
    message,
  })
  const known = () => useStatus.getState().samples.nuclei

  test('says why it cannot come, even if that is quicker than the answer to the click', async () => {
    answers['/api/samples/nuclei'] = () => {
      receive({ type: 'sample', sample: sample('loading') })
      receive({ type: 'sample', sample: sample('failed', 'There is no internet.') })
      return sample('loading')
    }
    await getSample('nuclei')
    expect(known()).toMatchObject({ state: 'failed', message: 'There is no internet.' })
  })

  test('comes also where the page hears no news', async () => {
    answers['/api/samples/nuclei'] = sample('loading')
    await getSample('nuclei')
    expect(known()?.state).toBe('loading')
    const checks = times('/api/check')
    answers['/api/samples'] = [sample('here')]
    await loadSamples()
    expect(known()?.state).toBe('here')
    expect(times('/api/check')).toBe(checks + 1) // now the workflow can run
  })
})

test('runs of other pages change no light', () => {
  receive({ type: 'runs', runs: [info('9')] })
  happened('9', 1, { type: 'run_started', nodes: NODES })
  happened('9', 2, light('threshold', 'running'))
  expect(states()).toEqual(['stale', 'stale', 'stale'])
})

test('a node is drawn again only if its result is another one', async () => {
  answers['/api/results/look/item'] = { key: 'a', nodes: { threshold: item('cached', 'one') } }
  adjust(0.9)
  await vi.advanceTimersByTimeAsync(300)
  const before = useStatus.getState().shown.threshold
  expect(before).toMatchObject({ fresh: true })
  await check()
  expect(useStatus.getState().shown.threshold).toBe(before)
})
