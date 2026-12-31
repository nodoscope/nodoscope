import { create } from 'zustand'
import { ask } from '../api/ask'
import type { ModelCard, ModelInfo } from '../api/contracts.gen'
import type { News } from '../api/news'
import { useFlow } from './flow'
import { attempt } from './screen'
import { check } from './status'

// Trained networks: those that come with Nodoscope, those of the user, and those that are on their way.

type Models = Record<string, ModelInfo>

/** By their id. null: the server hasn't said yet which there are. */
export const useModels = create<{ all: Models | null }>()(() => ({ all: null }))

const { getState: get, setState: set } = useModels
const all = (): Models => get().all ?? {}

export async function loadModels() {
  const found = await ask<ModelInfo[]>('/api/models')
  set({ all: Object.fromEntries(found.map((model) => [model.card.id, model])) })
}

// --- news ---

/** How often the server has told us something about a model. An answer from before the last news is an old one. */
const told = new Map<string, number>()

export function hearOfModel(news: Extract<News, { type: 'model' | 'model_gone' }>) {
  const id = news.type === 'model' ? news.model.card.id : news.id
  told.set(id, (told.get(id) ?? 0) + 1)
  keep(id, news.type === 'model' ? news.model : null)
}

/** Nodes may be able to run now, or they can't any more. */
function keep(id: string, model: ModelInfo | null) {
  const { [id]: old, ...others } = all()
  set({ all: model ? { ...all(), [id]: model } : others })
  if (ready(old) !== ready(model)) void check()
}

/** Changes with everything that can change a result. */
const ready = (model: ModelInfo | null | undefined): string =>
  model?.state === 'here' ? JSON.stringify(model.card) : ''

/** Asks for something, and takes over the answer unless there were news in the meantime. */
async function change(id: string, question: () => Promise<ModelInfo>): Promise<ModelInfo> {
  const before = told.get(id)
  const model = await question()
  if (told.get(id) === before) keep(id, model)
  return model
}

// --- what the user can do ---

/** Downloads its file. The card may also be from somebody's workflow. */
export const getModel = (card: ModelCard) =>
  attempt(() => change(card.id, () => ask<ModelInfo>('/api/models', { body: { card } })))

/** Copies the file of the user. Refused with the code "exists" if another model has this id. */
export const addModel = (card: ModelCard, path: string) =>
  change(card.id, () => ask<ModelInfo>('/api/models', { body: { card, path } }))

/** Describes a model of the user in another way. */
export const describeModel = (card: ModelCard) =>
  change(card.id, () => ask<ModelInfo>(place(card.id), { method: 'PUT', body: card }))

/** Refused as long as a node uses it, on Windows. */
export const removeModel = (id: string) => ask<void>(place(id), { method: 'DELETE' })

const place = (id: string) => `/api/models/${encodeURIComponent(id)}`

// --- what a workflow means when it names a model ---

/** `saved` is the card that the workflow brings along. The same rule is in engine/models.py. */
export function cardFor(id: string, saved: ModelCard | undefined, models: Models | null): ModelCard | null {
  const here = models?.[id]?.card ?? null
  return saved && here?.file.sha256 !== saved.file.sha256 ? saved : here
}

export function useCard(id: string): ModelCard | null {
  const saved = useFlow((flow) => flow.graph.requires.models?.[id])
  return useModels((models) => cardFor(id, saved, models.all))
}
