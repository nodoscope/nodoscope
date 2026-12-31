// @vitest-environment jsdom
import { beforeEach, describe, expect, test, vi } from 'vitest'
import type { ModelCard, ModelInfo } from '../api/contracts.gen'
import { cardFor, getModel, hearOfModel, useModels } from './models'
import * as status from './status'

const card = (id: string, content: string, more: Partial<ModelCard> = {}): ModelCard => ({
  id,
  name: id,
  task: 'detect',
  file: { sha256: content, bytes: 100 },
  classes: ['leaf'],
  input: { width: 64, height: 64 },
  output: { layout: 'table' },
  ...more,
})
const model = (one: ModelCard, state: ModelInfo['state'], done = 0): ModelInfo => ({
  card: one,
  own: true,
  state,
  done,
  message: '',
  fits: null,
})
const news = (one: ModelInfo) => hearOfModel({ type: 'model', model: one })
const stateOf = (id: string) => useModels.getState().all?.[id]?.state

const check = vi.spyOn(status, 'check').mockResolvedValue()

beforeEach(() => {
  check.mockClear()
  useModels.setState({ all: null })
})

describe('what a workflow means when it names a model', () => {
  const [here, there] = [card('wheat', 'a'), card('wheat', 'b')]
  const models = { wheat: model(here, 'here') }

  test('the one on this computer, if it is the same file. Its description may be newer', () => {
    expect(cardFor('wheat', undefined, models)).toBe(here)
    expect(cardFor('wheat', card('wheat', 'a', { score: 0.1 }), models)).toBe(here)
  })

  test('the one of the workflow, if the name stands for another file here, or for none', () => {
    expect(cardFor('wheat', there, models)).toBe(there)
    expect(cardFor('wheat', there, null)).toBe(there)
    expect(cardFor('oats', undefined, models)).toBeNull()
  })
})

describe('news', () => {
  const wheat = card('wheat', 'a')

  test('the workflow is checked again when a model arrives, goes away or is described in another way', () => {
    news(model(wheat, 'loading', 10))
    news(model(wheat, 'loading', 60))
    expect(check).toHaveBeenCalledTimes(0)
    news(model(wheat, 'here', 100))
    expect(check).toHaveBeenCalledTimes(1)
    news(model(wheat, 'here', 100))
    expect(check).toHaveBeenCalledTimes(1)
    news(model({ ...wheat, score: 0.3 }, 'here', 100))
    expect(check).toHaveBeenCalledTimes(2)
    hearOfModel({ type: 'model_gone', id: 'wheat' })
    expect(check).toHaveBeenCalledTimes(3)
    expect(useModels.getState().all).toEqual({})
  })

  test('an answer that arrives after the news is an old one', async () => {
    let arrive = (_: Response) => {}
    vi.stubGlobal('fetch', () => new Promise<Response>((done) => (arrive = done)))
    const asked = getModel(wheat)
    news(model(wheat, 'here', 100)) // it was a very small file
    arrive(Response.json(model(wheat, 'loading')))
    await asked
    expect(stateOf('wheat')).toBe('here')
    const again = getModel(wheat)
    arrive(Response.json(model(wheat, 'failed')))
    await again
    expect(stateOf('wheat')).toBe('failed')
    vi.unstubAllGlobals()
  })
})
