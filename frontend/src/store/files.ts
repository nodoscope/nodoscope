import { ask, explain, Refused } from '../api/ask'
import type { Handover, OpenedWorkflow, RunInfo, SavedResults, Upload } from '../api/contracts.gen'
import { here, returnTo } from '../canvas/view'
import { adviceFor, endingOf } from '../dialogs/unreadable'
import { inputOf } from '../graph/catalog'
import { fromText } from '../graph/clipboard'
import { infoOf } from '../graph/connect'
import { toWorkflow } from '../graph/convert'
import { filesMissing, withFilesOf } from '../graph/files'
import { EMPTY, type Graph, type Point, type Port } from '../graph/types'
import { count, t } from '../i18n'
import { size } from '../i18n/time'
import { isNetwork } from '../models/card'
import { addWithFiles, finishTyping, modelUnder, setFiles } from './actions'
import { asText, useFlow } from './flow'
import { catalog, loadLibrary, useLibrary } from './library'
import { attempt, openDialog, say, unsay, useScreen } from './screen'
import { forgetResults, isCurrent, isOpen, run, useStatus } from './status'
import { bringPicture, chooseFile, openWizard } from './wizard'

// Workflows and results as files. The server reads and writes them, because a browser may not.

export type Recent = { path: string; name: string }
/** Changes that nobody saved. They survive the end of the page */
export type Unsaved = OpenedWorkflow & { at: number }

const RECENT = 'nodoscope.recent'
const UNSAVED = 'nodoscope.unsaved'
const MOST_RECENT = 12

function read<T>(name: string): T | null {
  try {
    return JSON.parse(localStorage.getItem(name) ?? 'null') as T | null
  } catch {
    return null
  }
}

function write(name: string, value: unknown) {
  try {
    localStorage.setItem(name, JSON.stringify(value))
  } catch {
    // The storage is full or switched off. Nothing here is needed to go on.
  }
}

// --- opening ---

export const recentFiles = (): Recent[] => read<Recent[]>(RECENT) ?? []

function remember(path: string, name: string) {
  const others = recentFiles().filter((file) => file.path !== path)
  write(RECENT, [{ path, name }, ...others].slice(0, MOST_RECENT))
}

const forget = (path: string) =>
  write(
    RECENT,
    recentFiles().filter((file) => file.path !== path),
  )

export const isChanged = (): boolean => {
  const { graph, saved } = useFlow.getState()
  return graph.nodes.length > 0 && asText(graph) !== saved
}

export const unsavedWork = (): Unsaved | null => read<Unsaved>(UNSAVED)

/** Called before the graph on the screen goes away. True if there was something to keep. */
export function keepUnsaved(): boolean {
  if (!isChanged()) return false
  const { graph, path, folder } = useFlow.getState()
  write(UNSAVED, { workflow: toWorkflow(graph), path, folder, at: Date.now() } satisfies Unsaved)
  return true
}

/** Shows another workflow. Unsaved changes to the old one can be brought back, so nobody has to answer a question. */
export function show(found: OpenedWorkflow, unsaved = false) {
  const kept = keepUnsaved()
  useScreen.setState({ watched: null, drawing: false, dialog: null, adding: null })
  forgetResults()
  returnTo(null)
  useFlow.getState().open(found, unsaved)
  if (found.path) remember(found.path, found.workflow.name ?? '')
  if (kept) say('info', t('file.kept'), { action: { label: t('file.back'), run: bringBack } })
}

export function bringBack() {
  const found = unsavedWork()
  if (found) show(found, true)
}

/** An empty canvas needs nodes, so their list opens too. */
export function newFlow() {
  show({ workflow: toWorkflow(EMPTY), path: null, folder: null })
  useScreen.setState({ panel: 'nodes' })
}

export async function openPath(path: string) {
  await attempt(async () => {
    try {
      show(await ask<OpenedWorkflow>('/api/workflow', { query: { path } }))
    } catch (problem) {
      if (problem instanceof Refused && problem.code === 'gone') forget(path)
      throw problem
    }
  })
}

const ROOM = 900 // pixels that a window needs to show a panel beside the canvas

/**
 * A finished workflow with sample images. `own`: for images of the user, who chooses them right away and gets a guide.
 * `files`: a workflow in which they are chosen already.
 */
export const openTemplate = (id: string, own = false, files?: Graph) =>
  attempt(async () => {
    const found = await ask<OpenedWorkflow>(`/api/templates/${encodeURIComponent(id)}`, { query: { own } })
    if (!useLibrary.getState().ready) await loadLibrary()
    show(found)
    if (!own) {
      useFlow.setState({ template: id })
      return
    }
    if (innerWidth > ROOM) useScreen.setState({ panel: 'guide' })
    if (files) useFlow.getState().edit((graph) => withFilesOf(catalog(), files, graph))
    const [first] = filesMissing(catalog(), useFlow.getState().graph)
    if (first) openDialog({ name: 'files', ...first })
  })

/** For whoever has put their own images into a workflow that is set up for its samples. */
export async function openOwnVersion() {
  const { template, graph } = useFlow.getState()
  if (template) await openTemplate(template, true, graph)
}

export const openRun = (id: string) =>
  attempt(async () => show(await ask<OpenedWorkflow>(`/api/runs/${encodeURIComponent(id)}/workflow`), true))

/** What an assistant has set up for the page that opens now. */
export const openHandover = (id: string) =>
  attempt(async () => {
    const { opened, unsaved } = await ask<Handover>(`/api/handovers/${encodeURIComponent(id)}`)
    show(opened, unsaved)
  })

// --- files that were dropped on the page ---

const IMAGE = /\.(tiff?|png|jpe?g|bmp)$/i
const REGIONS = /\.(gpkg|geojson|shp|zip|kml|kmz|fgb)$/i
const TABLE = /\.(csv|tsv|xlsx|ods|parquet)$/i
/** These belong to another file with the same name: what a shapefile says about its plots, or where a map is. */
const BESIDE = /\.(shx|dbf|prj|cpg|tfw|tifw|wld|msk|aux\.xml)$/i
const KNOWN = [IMAGE, REGIONS, TABLE, BESIDE]
const MAY_CARRY = /\.(json|geojson|gpkg|html?|pdf|png|tiff?|jpe?g|xlsx)$/i
const EXCEL = /\.xlsx$/i
/** What programs for marking objects write at the beginning of a file: COCO and LabelMe, Pascal VOC, and YOLO */
const MARKED = {
  json: /"(images|annotations|categories|shapes)"\s*:/,
  xml: /<annotation/,
  txt: /^\s*\d+(\s+[\d.]+){4}/,
}
const [LOOK_AT, PART] = [20, 131_072] // so many files of each kind, and so many bytes of each

/**
 * One file may be a workflow or a result that carries one. Everything else is something to work with. An Excel table can
 * be both, because people type their own counts into it: only an empty canvas gets the workflow without a question.
 */
export async function dropped(files: File[], at?: Point) {
  const { dialog } = useScreen.getState()
  if (dialog?.name === 'wizard') {
    droppedOnWizard(files)
    return
  }
  if (dialog?.name === 'files') {
    await attempt(() => droppedFor(dialog, files))
    return
  }
  const [first] = files
  let carried: OpenedWorkflow | null = null
  if (first && files.length === 1 && (await mayCarry(first).catch(() => true))) {
    try {
      const query = { name: first.name }
      carried = await ask<OpenedWorkflow>('/api/workflow/read', { query, body: first })
      if (!EXCEL.test(first.name) || !useFlow.getState().graph.nodes.length) {
        show(carried)
        return
      }
    } catch (problem) {
      const useful = KNOWN.some((kind) => kind.test(first.name)) || (await marked(files)).length
      if (!(useful && problem instanceof Refused && problem.code === 'bad_file')) {
        await attempt(() => Promise.reject(problem))
        return
      }
    }
  }
  const of = (kind: RegExp) => files.filter((file) => kind.test(file.name))
  // A photo and all the rest that is about it go to one place. Every file with plots needs a node of its own.
  const groups = [
    { type: 'core.load_images', group: of(IMAGE) },
    ...of(REGIONS).map((file) => ({ type: 'core.load_regions', group: [file] })),
    { type: 'core.load_table', group: of(TABLE) },
    { type: 'core.load_objects', group: await marked(files) },
  ].filter(({ group }) => group.length)
  const network = files.find(({ name }) => isNetwork(name))
  const others = files.filter((file) => !BESIDE.test(file.name) && !groups.some(({ group }) => group.includes(file)))
  const hint = adviceFor(others.map(({ name }) => endingOf(name))) ?? t('drop.known')
  if (!groups.length && !network) {
    say('bad', t('drop.unknown'), { hint })
    return
  }
  await attempt(async () => {
    const together: string[] = []
    for (const { type, group } of groups) {
      const paths = await upload([...group, ...files.filter((file) => belongs(file, group))])
      const node = addWithFiles(type, paths.slice(0, group.length), at, together)
      if (node) together.push(node)
    }
    const workflow = carried
    const action = { label: t('drop.workflow'), run: () => workflow && show(workflow) }
    if (first && workflow) say('info', t('drop.both', { name: first.name }), { action })
  })
  if (!network) {
    if (others.length) say('info', count('drop.left', others.length), { hint })
    return
  }
  // Whoever is choosing a model for a node wants this one. The images from above are there by now to try it with.
  const { node, port } = dialog?.name === 'models' ? dialog : {}
  const to = node && port ? { node, port } : at && !dialog ? modelUnder(at) : null
  openWizard({ to, at: at ?? here(), path: bringNetwork(network, files) })
}

const byName = new Intl.Collator(undefined, { numeric: true })

/** A folder stands for the files in it, but not for those in the folders below. */
export async function filesIn(data: DataTransfer): Promise<File[]> {
  // The browser forgets them as soon as this function waits for something.
  const items = [...data.items].filter(({ kind }) => kind === 'file')
  const all = items.map((item) => [item.webkitGetAsEntry(), item.getAsFile()] as const)
  const found = all.map(async ([entry, file]) => {
    if (entry?.isDirectory) return inFolder(entry as FileSystemDirectoryEntry)
    return file ? [file] : []
  })
  return (await Promise.all(found)).flat()
}

async function inFolder(folder: FileSystemDirectoryEntry): Promise<File[]> {
  const reader = folder.createReader()
  const some = () => new Promise<FileSystemEntry[]>((done, failed) => reader.readEntries(done, failed))
  const entries: FileSystemEntry[] = []
  for (let part = await some(); part.length; part = await some()) entries.push(...part) // it never gives all at once
  const files = entries.filter(({ isFile, name }) => isFile && !name.startsWith('.')) as FileSystemFileEntry[]
  files.sort((a, b) => byName.compare(a.name, b.name))
  return Promise.all(files.map((entry) => new Promise<File>((done, failed) => entry.file(done, failed))))
}

/** A photo, a map or a table can be large, so it isn't sent only to hear that it holds no workflow. */
async function mayCarry(file: File) {
  if (!MAY_CARRY.test(file.name)) return false
  const sign = IMAGE.test(file.name) ? 'nodoscope' : EXCEL.test(file.name) ? 'customXml/' : null
  if (!sign) return true
  const ends = [file.slice(0, PART), file.slice(-PART)].map((part) => part.text())
  return (await Promise.all(ends)).some((text) => text.includes(sign))
}

/** Those that say what is on images. Many other files have the same endings, such as a list of notes. */
async function marked(files: File[]): Promise<File[]> {
  const found = Object.entries(MARKED).map(async ([ending, begin]) => {
    const all = files.filter(({ name }) => name.toLowerCase().endsWith(`.${ending}`) && !BESIDE.test(name))
    const texts = await Promise.all(all.slice(0, LOOK_AT).map((file) => file.slice(0, PART).text()))
    return texts.some((text) => begin.test(text)) ? all : []
  })
  return (await Promise.all(found)).flat()
}

/** The user is choosing files for this input, and has dropped them on the dialog. */
async function droppedFor({ node, port, type }: Port & { type?: string }, files: File[]) {
  const info = type ? catalog().byId.get(type) : infoOf(catalog(), useFlow.getState().graph, node)
  const picker = inputOf(info, port)?.picker
  const all = files.filter(({ name }) => picker?.endings.includes(endingOf(name)))
  const chosen = picker?.many ? all : all.slice(0, 1)
  if (!chosen.length) {
    const advice = adviceFor(files.map(({ name }) => endingOf(name)))
    say('bad', t('drop.unknown'), { hint: advice ?? t('files.possible', { kinds: picker?.endings.join(', ') ?? '' }) })
    return
  }
  const paths = await upload([...chosen, ...files.filter((file) => belongs(file, chosen))])
  openDialog(null)
  setFiles(node, port, chosen.length === 1 ? (paths[0] ?? '') : paths.slice(0, chosen.length), type)
}

/** Another file for the model, or an image to try it with. */
function droppedOnWizard(files: File[]) {
  const network = files.find(({ name }) => isNetwork(name))
  const image = files.find(({ name }) => IMAGE.test(name))
  if (network) void chooseFile(bringNetwork(network, files))
  if (image) void bringPicture(image.name, bring([image, ...files.filter((file) => belongs(file, [image]))]))
  if (!network && !image) say('bad', t('drop.unknown'), { hint: t('drop.known') })
}

/** Its numbers can be in more files, with any name. */
const bringNetwork = (network: File, files: File[]) =>
  bring([
    network,
    ...files.filter(({ name }) => ![isNetwork(name), ...KNOWN.map((kind) => kind.test(name))].some(Boolean)),
  ])

/** For now. If the model is added, the server copies its file to where it belongs. */
const bring = async (files: File[]): Promise<string> => (await upload(files, false))[0] ?? ''

function belongs({ name }: File, group: File[]): boolean {
  return BESIDE.test(name) && group.some((file) => name.startsWith(file.name.replace(/[^.]*$/, '')))
}

const AT_ONCE = 4
const PATIENCE = 600 // milliseconds until the user hears what takes so long
const LARGE = 1e8 // bytes that nobody wants to have twice without a reason

/** Where the server has put them. Without `keep`, it deletes them again some time later. */
async function upload(files: File[], keep = true): Promise<string[]> {
  const { id } = await ask<Upload>('/api/uploads', { method: 'POST', query: { keep } })
  const paths: string[] = []
  const told = tellAboutCopying(files)
  let next = 0
  const work = async () => {
    while (next < files.length) {
      const at = next
      next += 1
      const file = files[at]
      if (!file) return
      paths[at] = await ask<string>(`/api/uploads/${id}/${encodeURIComponent(file.name)}`, {
        method: 'PUT',
        body: file,
      })
      told.oneMore()
    }
  }
  try {
    await Promise.all(Array.from({ length: AT_ONCE }, work))
  } finally {
    told.end()
  }
  return paths
}

function tellAboutCopying(files: File[]) {
  const about = 'copying'
  const bytes = files.reduce((sum, file) => sum + file.size, 0)
  const hint = bytes > LARGE ? t('drop.copying.hint') : ''
  let done = 0
  const tell = () => say('work', count('drop.copying', files.length, { size: size(bytes), done }), { about, hint })
  const timer = setTimeout(tell, PATIENCE)
  return {
    oneMore() {
      done += 1
      // Not before the time has come, nor after the user has closed the message.
      if (useScreen.getState().messages.some((message) => message.about === about)) tell()
    },
    end() {
      clearTimeout(timer)
      unsay(about)
    },
  }
}

/** Text from the clipboard or a dropped link. */
export function openText(text: string): boolean {
  const workflow = fromText(text)
  if (workflow) show({ workflow, path: null, folder: null }, true)
  return workflow !== null
}

// --- saving the workflow ---

export async function save() {
  const { path } = useFlow.getState()
  if (path) await attempt(() => saveAs(path, true))
  else openDialog({ name: 'save' })
}

/** Refused with the code "exists" if there is another file and `replace` is false. */
export async function saveAs(path: string, replace: boolean) {
  finishTyping()
  const { graph, folder } = useFlow.getState()
  const body = { workflow: toWorkflow(graph), path, folder, replace }
  const found = await ask<OpenedWorkflow>('/api/workflow', { method: 'PUT', body })
  useFlow.getState().savedAs(found, graph)
  if (found.path) remember(found.path, graph.name)
  const old = unsavedWork()
  if (old && old.path === path) localStorage.removeItem(UNSAVED)
  say('good', t('file.saved', { name: (found.path ?? path).split(/[\\/]/).at(-1) ?? '' }))
}

// --- saving results ---

/** Runs whose results are saved as soon as they have finished, and where. */
const wanted = new Map<string, { folder: string; replace: boolean }>()

export const showFolder = (path: string) => attempt(() => ask('/api/open-folder', { method: 'POST', query: { path } }))

/** Refused with the code "not_empty" if there is something in the folder and `replace` is false. */
export async function saveRun(id: string, folder: string, replace: boolean) {
  const found = await ask<SavedResults>(`/api/runs/${id}/save`, { body: { folder, replace } })
  const action = { label: t('results.show'), run: () => void showFolder(found.folder) }
  say('good', t('results.saved', { folder: found.folder }), { action })
}

/** Of the graph on the screen. If they aren't complete yet, it runs first, and what is in the cache costs no time. */
export async function saveResults(folder: string, replace: boolean) {
  const { run: last } = useStatus.getState()
  if (last && !isOpen(last.info) && isCurrent(useStatus.getState())) await saveRun(last.info.id, folder, replace)
  else wanted.set((await run()).id, { folder, replace })
}

/** Called for every run of this page that has ended. True if its results are being saved now. */
export function finished(info: RunInfo): boolean {
  const place = wanted.get(info.id)
  wanted.delete(info.id)
  if (!place || (info.state !== 'done' && info.state !== 'failed')) return false
  saveRun(info.id, place.folder, place.replace).catch((problem) => {
    const { message, hint } = explain(problem)
    const action = { label: t('results.save'), run: () => openDialog({ name: 'results', of: info }) }
    say('bad', message, { hint, action })
  })
  return true
}
