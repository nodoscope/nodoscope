import { type MouseEvent, useEffect, useState } from 'react'
import type { FileEntry, FolderView, JsonValue } from '../api/contracts.gen'
import { focusNode } from '../canvas/view'
import { stepOf } from '../graph/types'
import { count, t } from '../i18n'
import { setFiles } from '../store/actions'
import { useFlow } from '../store/flow'
import { catalog } from '../store/library'
import { openDialog } from '../store/screen'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { Browser, FileRow, Folders, Others, useFolder } from './Browser'
import { fits, wholeFolder } from './names'

const IMAGES = ['.tif', '.png', '.jpg']

/** Files for an input of a node: a whole folder, a part of it, or single files. `type`: what the node is afterwards */
export function Files({ node, port, type }: { node: string; port: string; type?: string }) {
  const info = catalog().byId.get(type ?? stepOf(useFlow.getState().graph, node)?.data.type ?? '')
  const input = info?.inputs.find((each) => each.name === port)
  const endings = input?.picker?.endings ?? []
  const many = input?.picker?.many ?? false
  const pictures = IMAGES.some((ending) => endings.includes(ending))
  const folder = useFolder(pictures ? 'images' : endings.join(''), endings)
  const { view } = folder
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set())
  const [last, setLast] = useState('')
  const [part, setPart] = useState('')

  // The button that opened this dialog may be gone by now, and if a template opened it, there never was one.
  useEffect(
    () => () => {
      if (document.activeElement?.matches('body, [data-part=canvas]')) focusNode(node)
    },
    [node],
  )

  const files = view?.files.filter((file) => fits(file.name, part)) ?? []
  const some = files.filter((file) => chosen.has(file.path))
  const close = () => openDialog(null)
  const take = (value: JsonValue) => {
    setFiles(node, port, value, type)
    close()
  }
  const finish = () => {
    if (!view) return
    if (some.length) {
      const paths = some.map((file) => written(view, file))
      take(paths.length === 1 ? (paths[0] ?? '') : paths)
    } else take(wholeFolder(view, part))
  }

  function click(file: FileEntry, event: MouseEvent) {
    if (!many) {
      setChosen(new Set([file.path]))
      return
    }
    const next = new Set(chosen)
    const from = files.findIndex((each) => each.path === last)
    if (event.shiftKey && from >= 0) {
      const to = files.indexOf(file)
      for (const each of files.slice(Math.min(from, to), Math.max(from, to) + 1)) next.add(each.path)
    } else if (!next.delete(file.path)) next.add(file.path)
    setChosen(next)
    setLast(file.path)
  }

  const label = () => {
    if (some.length) return count('files.use', some.length)
    return part ? count('files.usePart', files.length) : count('files.useAll', files.length + (view?.more ?? 0))
  }
  const kinds = endings.join(', ')
  return (
    <Dialog
      title={t('files.choose', { what: input?.label.toLowerCase() ?? '' })}
      size="w-[54rem]"
      onClose={close}
      footer={
        <>
          {many && (
            <label className="mr-auto flex items-center gap-2 text-soft" data-tip={t('files.part.tip')}>
              {t('files.part')}
              <input
                type="text"
                value={part}
                placeholder="_w1"
                spellCheck={false}
                onChange={(event) => setPart(event.target.value)}
                className="field w-32!"
              />
            </label>
          )}
          <Button onClick={close}>{t('cancel')}</Button>
          <Button look="main" disabled={!some.length && (!many || !files.length)} onClick={finish}>
            {many ? label() : t('files.useOne')}
          </Button>
        </>
      }
    >
      <Browser folder={folder} hint={t(many ? 'files.dropMany' : 'files.dropOne')}>
        {view && (
          <>
            <Folders
              view={view}
              go={(path) => {
                setChosen(new Set())
                return folder.go(path)
              }}
            />
            {files.map((file) => (
              <FileRow
                key={file.path}
                file={file}
                picture={pictures}
                chosen={chosen.has(file.path)}
                onClick={(event) => click(file, event)}
                onDoubleClick={() => take(written(view, file))}
              />
            ))}
            <Others view={view} kinds={kinds} images={pictures} />
          </>
        )}
      </Browser>
    </Dialog>
  )
}

/** Sample data has a name that works on every computer. */
const written = (view: FolderView, file: FileEntry): string => (view.sample ? `${view.sample}/${file.name}` : file.path)
