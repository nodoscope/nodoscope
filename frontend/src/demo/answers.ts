import type { CheckRequest, Handover, Pyramid, Refusal, RunRequest } from '../api/contracts.gen'
import type { News } from '../api/news'
import { reach } from '../api/reach'
import { t } from '../i18n'
import { say } from '../store/screen'
import { type Recording, StandIn, Unknown } from './standin'
import { columnOf, pageOf, type Table } from './table'
import { tileWith } from './tiles'

// What the page asks the server for, and where the answer is in a recording. The routes are in documentation/spec/http.md.

const loaded = new Map<string, Promise<unknown>>()

/** A file of the recording, loaded once. */
function load<T>(url: string, read: (answer: Response) => Promise<T>): Promise<T> {
  const old = loaded.get(url) as Promise<T> | undefined
  const found = old ?? fetch(url).then((answer) => (answer.ok ? read(answer) : Promise.reject(new Unknown())))
  if (!old) {
    loaded.set(url, found)
    found.catch(() => loaded.delete(url))
  }
  return found
}

/** What a link leads to if the recording doesn't have the file. */
const NO_FILE = '#not-recorded'

function refuseToSave(event: MouseEvent) {
  const link = event.target instanceof Element && event.target.closest('a[download]')
  if (!link || link.getAttribute('href') !== NO_FILE) return
  event.preventDefault()
  event.stopPropagation()
  say('bad', t('demo.file'), { hint: t('demo.file.hint') })
}

/** A page with nothing but this text. */
const sheet = (text: string) =>
  `data:text/html;charset=utf-8,${encodeURIComponent(`<!doctype html><title>${text}</title><p style="font: 1rem system-ui">${text}</p>`)}`

/** From now on, the page gets its answers from this recording, which is in the folder `home`. */
export function playFrom(recording: Recording, home: string) {
  const listeners = new Set<(news: News) => void>()
  const standIn = new StandIn(recording, (news) => {
    for (const listener of listeners) listener(news)
  })
  const made = (id: string, name: string) => `${home}/made/${id}/${encodeURIComponent(name)}`

  /** Pictures and files, which the browser loads by itself. */
  reach.place = (address) => {
    const { path, query } = apart(address)
    const id = query.get('id') ?? ''
    const usual = !['low', 'high', 'channel'].some((name) => query.has(name))
    if (path === 'artifact/tile' && usual) return made(id, tileIn(query))
    if (path === 'artifact/preview') return made(id, 'small.webp')
    if (path === 'artifact/describe') return made(id, 'about.json')
    if (path === 'artifact/page') return recording.pages.includes(id) ? made(id, 'page.html') : sheet(t('demo.page'))
    if (path === 'artifact/points') return made(id, 'points.bin')
    if (path === 'artifact/shapes') return made(id, 'shapes.bin') // all of them, whatever part was asked for
    if (path === 'problem-report') return `data:text/plain;charset=utf-8,${encodeURIComponent(t('demo.problem'))}`
    if (/^templates\/.+\/picture$/.test(path)) return `${home}/${path.split('/')[1]}.webp`
    const file = query.get('artifact')
    if (/^results\/.+\/file$/.test(path) && file)
      return recording.files.includes(file) ? made(file, standIn.file(file)?.name ?? '') : NO_FILE
    return address
  }
  document.addEventListener('click', refuseToSave, { capture: true })

  reach.ask = async (address, init) => {
    const { path, query } = apart(address)
    if (!path) return fetch(address, init)
    await null // like every other answer, it comes later
    try {
      const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
      const found = await answer(init?.method ?? 'GET', path, query, body)
      return found instanceof Blob ? new Response(found) : Response.json(found)
    } catch (problem) {
      if (!(problem instanceof Unknown)) throw problem
      return Response.json(refusal(problem), { status: 400 })
    }
  }

  reach.listen = (_, { hear }) => {
    const tell = (news: News) => hear(JSON.stringify(news))
    setTimeout(() => {
      tell(standIn.hello())
      listeners.add(tell)
    })
    return () => listeners.delete(tell)
  }

  function refusal({ scene }: Unknown): Refusal {
    if (!scene) return { message: t('demo.cannot'), hint: t('demo.cannot.hint'), code: 'demo' }
    const { setting, takes, workflow } = scene
    const use = workflow.nodes?.[setting.node]
    const info = recording.library.nodes.find(({ id }) => id === use?.type)
    const values = takes.map(({ value }) => value)
    const names = {
      setting: info?.params?.find(({ name }) => name === setting.name)?.label ?? setting.name,
      node: use?.title ?? info?.name ?? setting.node,
      from: Math.min(...values),
      to: Math.max(...values),
      step: setting.step,
    }
    return { message: t('demo.settings'), hint: t('demo.settings.hint', names), code: 'demo' }
  }

  async function answer(method: string, path: string, query: URLSearchParams, body: unknown): Promise<unknown> {
    const [first = '', second = '', third = '', fourth = '', fifth = ''] = path.split('/')
    if (method === 'POST' && path === 'check') return standIn.check(body as CheckRequest)
    if (method === 'POST' && path === 'runs') return standIn.start(body as RunRequest)
    if (method === 'POST' && first === 'runs' && third === 'stop') return standIn.stop(second)
    if (method === 'POST' && path === 'page-problem') return null
    if (method !== 'GET') throw new Unknown()
    if (path === 'nodes') return recording.library
    if (path === 'state') return standIn.hello()
    if (path === 'models') return recording.models
    if (path === 'samples') return []
    const own = query.get('own') === 'true'
    if (path === 'templates') return own ? recording.own : recording.scenes.map(({ template }) => template)
    if (first === 'templates' && second && !own) return standIn.template(second)
    if (first === 'handovers') return { opened: standIn.template(second), unsaved: false } satisfies Handover
    if (path === 'runs') return standIn.runs()
    if (first === 'runs' && third === 'events') return standIn.events(second, Number(query.get('after') ?? 0))
    if (first === 'runs' && third === 'workflow') return standIn.workflowOf(second)
    if (first === 'runs' && second && !third) return standIn.run(second)
    if (first === 'results' && third === 'item') return standIn.item(second, query.get('key'))
    if (first === 'results' && third === 'nodes' && fifth === 'items')
      return standIn.items(second, decodeURIComponent(fourth))
    if (first === 'artifact') return artifact(second, query)
    throw new Unknown()
  }

  /** What has to be worked out, because nobody can record every order of a table and every brightness. */
  async function artifact(what: string, query: URLSearchParams): Promise<unknown> {
    const id = query.get('id') ?? ''
    if (what === 'rows') return pageOf(await table(id), query)
    if (what === 'column') return { values: columnOf(await table(id), query.get('name') ?? '') }
    if (what === 'tile') {
      const [about, tile] = await Promise.all([
        load(made(id, 'about.json'), (file): Promise<Pyramid> => file.json()),
        load(made(id, tileIn(query)), (file) => file.blob()),
      ])
      const channel = query.has('channel') ? Number(query.get('channel')) : undefined
      const { low = 0, high = 255 } = about.channels?.[channel ?? 0] ?? {}
      const given = (name: string, usual: number) => Number(query.get(name) ?? usual)
      return tileWith(tile, about, { low: given('low', low), high: given('high', high), channel }, recording.gamma)
    }
    throw new Unknown()
  }

  const table = (id: string) => load(made(id, 'rows.json'), (file): Promise<Table> => file.json())
}

const tileIn = (query: URLSearchParams) => `${['level', 'x', 'y'].map((name) => query.get(name)).join('-')}.webp`

/** What stands behind /api/, and what follows it. */
function apart(address: string): { path: string; query: URLSearchParams } {
  const [path = '', query = ''] = address.split('?')
  return { path: path.startsWith('/api/') ? path.slice('/api/'.length) : '', query: new URLSearchParams(query) }
}
