import { type ReactNode, useState } from 'react'
import { explain } from '../api/ask'
import type { FolderView, RunInfo } from '../api/contracts.gen'
import { t } from '../i18n'
import { openPath, saveAs, saveResults, saveRun } from '../store/files'
import { useFlow } from '../store/flow'
import { openDialog } from '../store/screen'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { Browser, FileRow, Folders, Others, useFolder } from './Browser'
import { free, inside } from './names'

const WORKFLOW = ['.json']
const PICTURES = ['.png', '.jpg', '.jpeg', '.tif', '.tiff']
const RESULTS = ['.json', '.html', '.pdf', ...PICTURES, '.geojson', '.gpkg', '.xlsx', '.csv']
const close = () => openDialog(null)

export function Open() {
  const [results, setResults] = useState(false)
  const endings = results ? RESULTS : WORKFLOW
  const folder = useFolder('workflows', endings)
  const { view, go } = folder
  return (
    <Dialog
      title={t('open.title')}
      size="w-[50rem]"
      onClose={close}
      footer={
        <>
          <label className="mr-auto flex items-center gap-2">
            <input type="checkbox" checked={results} onChange={() => setResults(!results)} />
            {t('open.results')}
          </label>
          <Button onClick={close}>{t('cancel')}</Button>
        </>
      }
    >
      <Browser folder={folder}>
        {view && (
          <>
            <Folders view={view} go={go} />
            {view.files.map((file) => (
              <FileRow key={file.path} file={file} onClick={() => void openPath(file.path)} />
            ))}
            <Others view={view} kinds={endings.join(', ')} />
          </>
        )}
      </Browser>
    </Dialog>
  )
}

const ENDING = '.nodoscope.json'
const nameOf = (path: string) => path.split(/[\\/]/).at(-1) ?? ''

export function Save() {
  const { graph, path } = useFlow.getState()
  const name = path ? nameOf(path) : `${plain(graph.name) || t('file.unnamed')}${ENDING}`
  return (
    <NewName title={t('save.title')} purpose="workflows" endings={WORKFLOW} suggest={() => name} save={saveAs}>
      {(view, take) =>
        view.files.map((file) => <FileRow key={file.path} file={file} onClick={() => take(file.name)} />)
      }
    </NewName>
  )
}

/** Of one run, or of the workflow on the screen. That one runs first if its results aren't complete. */
export function SaveResults({ of }: { of?: RunInfo }) {
  const { graph } = useFlow.getState()
  const name = t('results.folder', { name: plain(of?.name ?? graph.name) || t('file.unnamed') })
  const save = (path: string, replace: boolean) => (of ? saveRun(of.id, path, replace) : saveResults(path, replace))
  return (
    <NewName
      title={t('results.title')}
      about={t('results.about')}
      purpose="results"
      endings={[]}
      suggest={({ folders }) => free(name, new Set(folders.map((folder) => folder.name.toLowerCase())))}
      save={save}
    />
  )
}

type NewNameProps = {
  title: string
  about?: string
  purpose: string
  endings: string[]
  /** The name that is there before the user types one */
  suggest: (view: FolderView) => string
  save: (path: string, replace: boolean) => Promise<void>
  /** What is in the folder already, besides other folders */
  children?: (view: FolderView, take: (name: string) => void) => ReactNode
}

/** Where a new file or folder goes, and what it is called. */
function NewName({ title, about, purpose, endings, suggest, save, children }: NewNameProps) {
  const [typed, setTyped] = useState<string | null>(null)
  const [taken, setTaken] = useState(false)
  const [trouble, setTrouble] = useState('')
  const [busy, setBusy] = useState(false)
  const folder = useFolder(purpose, endings)
  const { view, go } = folder
  const name = typed ?? (view ? suggest(view) : '')
  const ready = !!view && !!name.trim() && !busy

  async function finish(replace: boolean) {
    if (!ready) return
    setBusy(true)
    try {
      await save(inside(view.path, name.trim()), replace)
      close()
    } catch (problem) {
      const { code, message, hint } = explain(problem)
      const exists = code === 'exists' || code === 'not_empty'
      setTaken(exists)
      setTrouble(exists ? '' : `${message} ${hint}`)
      setBusy(false)
    }
  }
  const change = (next: string) => {
    setTyped(next)
    setTaken(false)
    setTrouble('')
  }
  return (
    <Dialog
      title={title}
      size="w-[50rem]"
      onClose={close}
      footer={
        <form
          className="flex w-full items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            void finish(false)
          }}
        >
          <label className="flex min-w-0 flex-1 items-center gap-2">
            {t('save.name')}
            <input
              type="text"
              value={name}
              spellCheck={false}
              onChange={(event) => change(event.target.value)}
              className="field h-7.5! max-w-80"
            />
            {taken && (
              <span role="alert" className="text-bad">
                {t('save.taken')}
              </span>
            )}
          </label>
          <Button onClick={close}>{t('cancel')}</Button>
          {taken ? (
            <Button look="main" disabled={!ready} onClick={() => void finish(true)}>
              {t('save.replace')}
            </Button>
          ) : (
            <Button look="main" type="submit" disabled={!ready}>
              {t('file.save')}
            </Button>
          )}
        </form>
      }
    >
      {about && <p className="mb-3 max-w-prose text-soft">{about}</p>}
      <Browser folder={folder} samples={false}>
        {view && (
          <>
            <Folders view={view} go={go} />
            {children?.(view, change)}
          </>
        )}
      </Browser>
      {trouble && (
        <div role="alert">
          <Box look="bad" className="mt-2" text={trouble} />
        </div>
      )}
    </Dialog>
  )
}

/** Without the characters that a file name can't have. */
const plain = (name: string): string =>
  name
    .replace(/[<>:"/\\|?*]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 80)
