import { type DragEvent, useLayoutEffect, useRef, useState } from 'react'
import { AddMenu } from './canvas/AddMenu'
import { Canvas } from './canvas/Canvas'
import { enter } from './canvas/view'
import { Assistant } from './dialogs/Assistant'
import { Files } from './dialogs/Files'
import { Help } from './dialogs/Help'
import { Open, Save, SaveResults } from './dialogs/OpenSave'
import { Start } from './dialogs/Start'
import { t } from './i18n'
import { Models } from './models/Models'
import { Wizard } from './models/Wizard'
import { Notes } from './panels/Notes'
import { SideBar } from './panels/SideBar'
import { TopBar } from './panels/TopBar'
import { dropped, filesIn } from './store/files'
import { useFlow } from './store/flow'
import { attempt, openDialog, useScreen } from './store/screen'
import { useChoices } from './store/viewer'
import { Button } from './ui/Button'
import { MenuLayer } from './ui/Menu'
import { TipLayer } from './ui/tip'
import { Viewer } from './viewer/Viewer'

export function App() {
  const [over, setOver] = useState(false)
  const viewer = useScreen((screen) => screen.viewer)
  const singleKeys = useScreen((screen) => screen.singleKeys)
  const covered = useChoices((choices) => choices.full) && viewer
  const holdsFiles = (event: DragEvent) => event.dataTransfer.types.includes('Files')
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: files can also be chosen in a dialog
    <div
      className="flex h-full flex-col"
      onDragOver={(event) => {
        if (!holdsFiles(event)) return
        event.preventDefault() // otherwise the browser would leave the page and show the file
        setOver(true)
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Element | null)) setOver(false)
      }}
      onDrop={(event) => {
        setOver(false)
        if (!holdsFiles(event)) return
        event.preventDefault()
        // Only on the canvas is it a place for a new node. Below a panel, nobody would see it.
        const onCanvas = (event.target as Element).closest('[data-part=canvas]')
        const at = onCanvas ? { x: event.clientX, y: event.clientY } : undefined
        void attempt(async () => dropped(await filesIn(event.dataTransfer), at))
      }}
    >
      <TopBar />
      <div className="relative flex min-h-0 flex-1">
        {/* Behind a viewer that takes the whole page, nothing can have the focus. */}
        <div className="contents" inert={covered}>
          <SideBar />
          <main
            data-part="canvas"
            tabIndex={-1}
            onKeyDown={enter}
            className="@container relative min-w-0 flex-1 outline-none"
          >
            <Canvas />
            <Empty />
            {!covered && <Notes />}
          </main>
        </div>
        {viewer && <Viewer />}
      </div>
      {over && <DropHint />}
      <CurrentDialog />
      <AddMenu />
      <MenuLayer singleKeys={singleKeys} />
      <TipLayer singleKeys={singleKeys} />
    </div>
  )
}

function DropHint() {
  const box = useRef<HTMLDivElement>(null)
  const dialog = useScreen((screen) => screen.dialog?.name)
  const text = dialog === 'wizard' ? 'drop.model' : dialog === 'files' ? 'drop.files' : 'drop.here'
  useLayoutEffect(() => box.current?.showPopover(), []) // above everything, also above a dialog
  return (
    <div
      ref={box}
      popover="manual"
      className="pointer-events-none fixed inset-2 size-auto rounded-2xl border-2 border-brand border-dashed bg-canvas/90 text-ink"
    >
      <p className="grid h-full place-content-center font-semibold text-xl">{t(text)}</p>
    </div>
  )
}

function CurrentDialog() {
  const dialog = useScreen((screen) => screen.dialog)
  if (dialog?.name === 'start') return <Start />
  if (dialog?.name === 'open') return <Open />
  if (dialog?.name === 'save') return <Save />
  if (dialog?.name === 'results') return <SaveResults of={dialog.of} />
  if (dialog?.name === 'help') return <Help />
  if (dialog?.name === 'assistant') return <Assistant />
  if (dialog?.name === 'files') return <Files node={dialog.node} port={dialog.port} type={dialog.type} />
  if (dialog?.name === 'models') return <Models {...dialog} />
  if (dialog?.name === 'wizard') return <Wizard />
  return null
}

function Empty() {
  const empty = useFlow((flow) => flow.graph.nodes.length === 0)
  if (!empty) return null
  return (
    <div className="pointer-events-none absolute inset-0 grid place-content-center justify-items-center gap-1 text-center">
      <h2 className="font-semibold text-lg">{t('canvas.empty.title')}</h2>
      <p className="text-soft">{t('canvas.empty.body')}</p>
      <Button className="pointer-events-auto mt-3" onClick={() => openDialog({ name: 'start' })}>
        {t('file.templates')}
      </Button>
    </div>
  )
}
