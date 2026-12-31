import { t } from '../i18n'
import type { Refusal } from './contracts.gen'
import { reach } from './reach'

/** Why something didn't work, in words for the user. The codes are in documentation/spec/http.md, and "offline" is ours. */
export class Refused extends Error {
  readonly code: string
  readonly hint: string

  constructor({ message, hint, code }: Refusal) {
    super(message)
    this.name = 'Refused'
    this.code = code
    this.hint = hint
  }
}

export type Query = Record<string, string | number | boolean | null | undefined>

type Options = { method?: 'GET' | 'POST' | 'PUT' | 'DELETE'; query?: Query; body?: unknown; signal?: AbortSignal }

/** For what the browser loads by itself. */
export const address = (path: string, query: Query = {}): string => reach.place(plain(path, query))

/** The address as it is in documentation/spec/http.md. */
function plain(path: string, query: Query = {}): string {
  const given = Object.entries(query).filter(([, value]) => value !== null && value !== undefined)
  const text = new URLSearchParams(given.map(([name, value]) => [name, String(value)])).toString()
  return text ? `${path}?${text}` : path
}

/** A question to the server. A body is sent as JSON, unless it is a file. */
export async function ask<T>(path: string, options: Options = {}): Promise<T> {
  const answer = await send(path, options)
  return (answer.status === 204 ? undefined : await answer.json()) as T
}

/** For answers that aren't JSON: pictures and long lists of numbers. */
export async function send(path: string, { method, query, body, signal }: Options = {}): Promise<Response> {
  const file = body instanceof Blob
  let answer: Response
  try {
    answer = await reach.ask(plain(path, query), {
      method: method ?? (body === undefined ? 'GET' : 'POST'),
      signal,
      ...(body === undefined
        ? {}
        : {
            body: file ? body : JSON.stringify(body),
            headers: { 'Content-Type': file ? 'application/octet-stream' : 'application/json' },
          }),
    })
  } catch (problem) {
    if (signal?.aborted) throw problem
    throw new Refused({ message: t('offline.message'), hint: t('offline.hint'), code: 'offline' })
  }
  if (!answer.ok) throw new Refused(await refusal(answer))
  return answer
}

const MOST_CONFESSED = 20 // of one page. More of them say nothing new
const MOST_PLACES = 6 // the parts of the page that it happened in, from the inside. The others are always the same
const confessed = new Set<string>()

/** Mistakes of the page go into the log of the server. So they are in the problem report that the user can save. */
export async function confess(problem: unknown, where = '') {
  if (problem instanceof DOMException && problem.name === 'AbortError') return // nobody waits for the answer any more
  const about = problem instanceof Error ? (problem.stack ?? String(problem)) : String(problem)
  const places = where.trim().split('\n').slice(0, MOST_PLACES)
  const text = [about, ...places].join('\n').trim().slice(0, 9000)
  if (confessed.has(text) || confessed.size >= MOST_CONFESSED) return
  confessed.add(text)
  try {
    await send('/api/page-problem', { body: { text } })
  } catch {
    // The user hears of the first mistake, not of this one.
  }
}

async function refusal(answer: Response): Promise<Refusal> {
  try {
    const body = (await answer.json()) as Refusal
    if (typeof body.message === 'string') return body
  } catch {
    // Not from Nodoscope itself
  }
  return { message: t('broken.message', { status: answer.status }), hint: '', code: 'broken' }
}

/** Every other mistake is one of ours, and the user should be able to report it. */
export function explain(problem: unknown): Refused {
  if (problem instanceof Refused) return problem
  void confess(problem)
  const text = problem instanceof Error ? problem.message : String(problem)
  return new Refused({ message: t('broken.page', { text }), hint: '', code: 'broken' })
}
