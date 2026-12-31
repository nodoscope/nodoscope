import { ask } from '../api/ask'
import type { ModelInfo, OpenedWorkflow, ProgramInfo, SampleInfo } from '../api/contracts.gen'
import { type Line, listen, type News } from '../api/news'
import { returnTo, type View, viewport } from '../canvas/view'
import { toWorkflow } from '../graph/convert'
import { stepOf } from '../graph/types'
import { count, t } from '../i18n'
import { seconds } from '../i18n/time'
import { warnedOf } from '../ui/icons'
import { preparePicture } from '../viewer/Visual'
import { goTo } from './actions'
import { finished, isChanged, keepUnsaved, openHandover, openRun } from './files'
import { useFlow } from './flow'
import { followItems, watchFailed } from './items'
import { loadLibrary, titleOf, toDraw, useLibrary } from './library'
import { hearOfModel, loadModels, useModels } from './models'
import { hearOfProgram, lookAtProgram, usePrograms } from './programs'
import { applyTheme, attempt, openDialog, say, useScreen, watch } from './screen'
import { listenToClipboard, listenToKeys } from './shortcuts'
import { check, isOpen, justEnded, receive, useStatus, watchFlow } from './status'

// Everything that begins with the page. It is outside of React, so it happens once.

type Draft = OpenedWorkflow & {
  unsaved: boolean
  template?: string | null
  view: View | null
  item: string | null
  givenUp?: string[]
  watched: string | null
}

const DRAFT = 'nodoscope.draft'
const WRITE_AFTER = 400 // milliseconds without a change

export function startSession() {
  applyTheme()
  useScreen.subscribe((now, old) => {
    if (now.theme !== old.theme) applyTheme()
  })
  listenToKeys()
  listenToClipboard()
  void openFirst()
  void attempt(loadLibrary)
  void attempt(loadModels)
  let greeted = false
  listen({
    news: (news: News) => {
      if (news.type === 'model' || news.type === 'model_gone') {
        hearOfModel(news)
        return
      }
      if (news.type === 'program') {
        hearOfProgram(news.program)
        return
      }
      receive(news)
      if (news.type === 'hello') void catchUp().catch(() => {}) // the next one tries again
      if (greeted) return
      greeted = true
      watchFlow() // from now on. The addresses of pictures depend on the first message
    },
    line: heard,
  })
  followItems()
  nameTheTab()
  keepDraft()
  tellAboutRuns()
  preparePicture()
}

function heard(line: Line) {
  const old = useStatus.getState().line
  useStatus.setState({ line })
  if (old === line || (line !== 'open' && line !== 'polling')) return
  if (!useLibrary.getState().ready) void attempt(loadLibrary)
  if (old !== 'lost' && old !== 'locked') return
  // The server may be a new one that has forgotten the results of the last check.
  void check()
  void attempt(loadModels)
}

/** What happened to downloads while nobody told this page: after an interruption, or where news can't arrive. */
async function catchUp() {
  const waits = (all: Record<string, SampleInfo | ModelInfo | ProgramInfo> | null) =>
    Object.values(all ?? {}).some((each) => each.state === 'loading')
  if (waits(useStatus.getState().samples)) {
    for (const sample of await ask<SampleInfo[]>('/api/samples')) receive({ type: 'sample', sample })
  }
  if (waits(useModels.getState().all)) {
    for (const model of await ask<ModelInfo[]>('/api/models')) hearOfModel({ type: 'model', model })
  }
  const programs = usePrograms.getState()
  if (waits(programs)) for (const { id } of Object.values(programs)) await lookAtProgram(id)
}

/**
 * What can stand in the address: what the command or an assistant has ready. Never a path. Every website can send
 * somebody to an address, and on Windows one look at a path is enough to introduce the user to another computer.
 */
const WANTED = { run: openRun, handover: openHandover }

/** What the address asks for, or what was here before the page was loaded again, or the templates. */
async function openFirst() {
  const wanted = new URLSearchParams(location.search)
  if (location.search) history.replaceState(null, '', location.pathname)
  for (const [name, open] of Object.entries(WANTED)) {
    const value = wanted.get(name)
    if (value) await open(value)
  }
  if (useFlow.getState().opened) return
  const draft = readDraft()
  if (!draft) {
    openDialog({ name: 'start' })
    return
  }
  const { unsaved, template = null, view, item, givenUp = [], watched, ...found } = draft
  returnTo(view)
  useFlow.getState().open(found, unsaved)
  useFlow.setState({ template })
  useStatus.setState({ item, givenUp })
  useScreen.setState({ watched })
}

function readDraft(): Draft | null {
  try {
    const draft = JSON.parse(sessionStorage.getItem(DRAFT) ?? 'null') as Draft | null
    return draft && Object.keys(draft.workflow.nodes ?? {}).length ? draft : null
  } catch {
    return null
  }
}

/** In this tab, so that loading the page again changes nothing. */
function keepDraft() {
  let timer = 0
  const write = () => {
    const { graph, path, folder, template } = useFlow.getState()
    const { item, givenUp } = useStatus.getState()
    const { watched } = useScreen.getState()
    const draft: Draft = {
      workflow: toWorkflow(graph),
      path,
      folder,
      unsaved: isChanged(),
      template,
      view: viewport(),
      item,
      givenUp,
      watched,
    }
    try {
      sessionStorage.setItem(DRAFT, JSON.stringify(draft))
    } catch {
      // The storage is full or switched off.
    }
  }
  useFlow.subscribe(({ graph }, old) => {
    if (graph === old.graph) return
    clearTimeout(timer)
    timer = window.setTimeout(write, WRITE_AFTER)
  })
  window.addEventListener('pagehide', () => {
    write()
    keepUnsaved() // for a tab that is closed
  })
}

/** So that several tabs can be told apart, and somebody who does something else meanwhile sees when a run is over. */
function nameTheTab() {
  let news: 'done' | 'trouble' | null = null // that nobody has seen yet
  const show = () => {
    const [{ graph }, { run }] = [useFlow.getState(), useStatus.getState()]
    const name = graph.name ? `${graph.name} · ${t('app.name')}` : t('app.name')
    const state = run && isOpen(run.info) && !run.info.quiet ? 'running' : news
    const title = state ? t(`tab.${state}`, { name }) : name
    if (document.title !== title) document.title = title
  }
  show()
  useFlow.subscribe(show)
  useStatus.subscribe((now, old) => {
    const run = justEnded(now, old)
    if (run && document.hidden && run.info.state !== 'stopped' && !run.info.quiet)
      news = run.info.state === 'done' ? 'done' : 'trouble'
    show()
  })
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) news = null
    show()
  })
}

/** A run may take long, so the user may be looking at something else when it ends. */
function tellAboutRuns() {
  useStatus.subscribe((now, old) => {
    const run = justEnded(now, old)
    if (!run) return
    const { info, lights } = run
    if (finished(info) || (info.quiet && info.state === 'done')) return
    const failed = Object.values(lights).filter((light) => light.state === 'failed')
    const [first] = failed
    const about = 'run'
    if (info.message) say('bad', info.message, { about })
    else if (info.state === 'done') {
      // Also without items that the user gave up. The nodes say what they were made without.
      const save = () => openDialog({ name: 'results', of: info })
      const action = info.only ? undefined : { label: t('results.save'), run: save }
      const { graph } = useFlow.getState()
      const waits = info.only ? undefined : stepOf(graph, toDraw(graph, lights, Object.keys(lights)) ?? '')
      const time = seconds(info.seconds ?? 0)
      const text = waits
        ? t('run.done.open', { seconds: time, node: titleOf(waits) })
        : t('run.done', { seconds: time })
      const warned = Object.values(lights).filter(warnedOf)
      const [node] = warned.flatMap((light) => stepOf(graph, light.node) ?? [])
      const hint = node ? count('run.warned', warned.length, { node: titleOf(node) }) : ''
      say('good', text, { hint, action, about })
    } else if (first) {
      const items = failed.reduce((sum, light) => sum + light.failed, 0)
      const show = () => {
        goTo(first.node)
        watch(first.node) // the viewer has the log
        void watchFailed(first.node)
      }
      const action = { label: t('run.failed.show'), run: show }
      say('bad', count('run.failed', items, { seconds: seconds(info.seconds ?? 0) }), { action, about })
    }
  })
}
