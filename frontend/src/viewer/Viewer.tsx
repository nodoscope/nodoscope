import { ChevronDown, Maximize2, Minimize2, X } from 'lucide-react'
import { memo, useEffect } from 'react'
import type { ItemResult, ResultItem } from '../api/contracts.gen'
import { keysOf } from '../canvas/keys'
import { reveal } from '../canvas/view'
import { ProblemButton } from '../dialogs/ProblemButton'
import { Drawing } from '../drawing/Drawing'
import { drawnIn } from '../graph/catalog'
import { inOrder } from '../graph/places'
import { firstOutput, isPicture, isWebPage } from '../graph/shown'
import { stepOf } from '../graph/types'
import { t } from '../i18n'
import { Notes } from '../panels/Notes'
import { useFlow } from '../store/flow'
import { titleOf, useInfo, useTitle } from '../store/library'
import { useScreen, watch } from '../store/screen'
import { lightOf, useStatus } from '../store/status'
import { choosePort, useChoices, useWatched } from '../store/viewer'
import { Button } from '../ui/Button'
import { lookOf } from '../ui/icons'
import { menuBelow } from '../ui/Menu'
import { Safe } from '../ui/Safe'
import { Splitter } from '../ui/Splitter'
import { Items, Together } from './Items'
import { DrawButton, Empty, Notices } from './Notices'
import { FileView, isTable, PageView, TableView } from './Others'
import { Visual } from './Visual'

const [NARROWEST, CANVAS] = [300, 320] // pixels for the viewer, and what the canvas keeps

/** What the nodes made, large enough to work with: pictures, outlines, tables and files. */
export function Viewer() {
  const width = useScreen((screen) => screen.viewerWidth)
  const full = useChoices((choices) => choices.full)
  const node = useWatched()
  const chosen = useScreen((screen) => screen.watched)
  const item = useStatus((status) => status.item)

  useEffect(() => {
    useChoices.setState({ showing: node })
    return () => useChoices.setState({ showing: null })
  }, [node])

  // The canvas has become smaller, and the node that the user has chosen should stay in sight. If the viewer goes on to
  // another one by itself, nothing moves: the user may be working somewhere else.
  useEffect(() => {
    const timer = setTimeout(() => chosen && reveal(chosen))
    return () => clearTimeout(timer)
  }, [chosen])

  useEffect(() => {
    if (!full) return
    const press = (event: KeyboardEvent) => {
      const other = document.querySelector('dialog[open], :popover-open, [role=menu]')
      if (event.key === 'Escape' && !event.defaultPrevented && !other) useChoices.setState({ full: false })
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  }, [full])

  return (
    <aside
      aria-label={t('viewer')}
      className={`flex min-h-0 ${
        full
          ? 'absolute inset-0 z-30'
          : 'max-w-[calc(100vw-20rem)] shrink-0 max-[900px]:absolute max-[900px]:inset-y-0 max-[900px]:right-0 max-[900px]:z-10'
      }`}
      style={full ? undefined : { width }}
    >
      {!full && (
        <Splitter
          label={t('viewer.width')}
          upright
          value={width}
          least={NARROWEST}
          most={Math.max(NARROWEST, innerWidth - CANVAS)}
          step={24}
          valueAt={({ x }) => innerWidth - x}
          onChange={(viewerWidth) => useScreen.setState({ viewerWidth: Math.round(viewerWidth) })}
        />
      )}
      <div data-part="viewer" className="viewer flex min-w-0 flex-1 flex-col bg-panel">
        {node ? (
          <Safe about={`${node} ${item}`} instead={(again) => <Stopped node={node} again={again} />}>
            <Content node={node} />
          </Safe>
        ) : (
          <>
            <header className="flex h-10 shrink-0 items-center justify-end border-line border-b px-1.5">
              <Corner />
            </header>
            <p className="p-4 text-soft">{t('viewer.empty')}</p>
          </>
        )}
        {full && <Notes />}
      </div>
    </aside>
  )
}

const Content = memo(function Content({ node }: { node: string }) {
  const shown = useStatus((status) => status.shown[node])
  const wanted = useChoices((choices) => choices.ports[node])
  const outputs = shown?.outputs ?? {}
  const chosen = wanted ? outputs[wanted]?.[0] : undefined
  const item = chosen ?? firstOutput(outputs)?.item
  const param = drawnIn(useInfo(useFlow((flow) => stepOf(flow.graph, node)?.data.type ?? '')))
  const drawing = useScreen((screen) => screen.drawing) && param
  // A report or a map of all images says so. If it was tried on one of them, the user may want to try another one.
  const ofAll = shown?.partial ? null : item?.together
  return (
    <>
      <header className="flex h-10 shrink-0 items-center gap-1 border-line border-b px-1.5">
        <NodeChoice node={node} />
        <span className="flex-1" />
        <DrawButton node={node} small />
        {!drawing && <OutputChoice node={node} outputs={outputs} item={item} />}
        <Corner />
      </header>
      {ofAll && !drawing ? <Together n={ofAll} /> : <Items />}
      {drawing ? (
        <Drawing node={node} param={drawing} />
      ) : (
        <>
          <Notices node={node} shown={shown} found={!!item} picture={!!item && isVisual(item)} ofAll={!!ofAll} />
          {item && <Result node={node} item={item} />}
        </>
      )}
    </>
  )
})

/** This result can't be shown. The others are still there, and so is the rest of the page. */
const Stopped = ({ node, again }: { node: string; again: () => void }) => (
  <>
    <header className="flex h-10 shrink-0 items-center gap-1 border-line border-b px-1.5">
      <NodeChoice node={node} />
      <span className="flex-1" />
      <Corner />
    </header>
    <Items />
    <Empty text={t('viewer.stopped')} hint={t('viewer.stopped.hint')}>
      <div className="flex flex-wrap gap-2">
        <Button onClick={again}>{t('load.again')}</Button>
        <ProblemButton />
      </div>
    </Empty>
  </>
)

const isVisual = (item: ResultItem): boolean =>
  item.type === 'File' ? isPicture(item) : !!(item.raster || item.rows?.raster) || item.type === 'Objects'

function Result({ node, item }: { node: string; item: ResultItem }) {
  if (isVisual(item)) return <Visual node={node} item={item} />
  if (isTable(item)) return <TableView node={node} item={item} />
  if (isWebPage(item)) return <PageView node={node} item={item} />
  return <FileView node={node} item={item} />
}

function Corner() {
  const full = useChoices((choices) => choices.full)
  return (
    <>
      <Button
        icon={full ? Minimize2 : Maximize2}
        small
        look="plain"
        tip={t(full ? 'viewer.narrow' : 'viewer.wide')}
        onClick={() => useChoices.setState({ full: !full })}
      />
      <Button
        icon={X}
        small
        look="plain"
        tip={t('viewer.close')}
        keys={keysOf('viewer')}
        onClick={() => {
          useChoices.setState({ full: false })
          useScreen.setState({ viewer: false })
        }}
      />
    </>
  )
}

/** Which node it is about. The menu has all of them, in the order of the workflow. */
function NodeChoice({ node }: { node: string }) {
  const title = useTitle(node)
  const open = (button: Element) => {
    const status = useStatus.getState()
    const entries = inOrder(useFlow.getState().graph.nodes).map((step) => ({
      label: titleOf(step),
      icon: lookOf(lightOf(status, step.id), step.data.mode).icon,
      pick: () => watch(step.id),
    }))
    menuBelow(button, entries, t('viewer.node'))
  }
  return (
    <button
      type="button"
      data-tip={t('viewer.node')}
      onClick={(event) => open(event.currentTarget)}
      className="flex h-7 min-w-0 items-center gap-1 rounded-md px-2 font-semibold hover:bg-hover"
    >
      <span className="truncate">{title}</span>
      <ChevronDown size={14} aria-hidden="true" className="shrink-0 text-faint" />
    </button>
  )
}

type OutputProps = { node: string; outputs: ItemResult['outputs']; item: ResultItem | undefined }

/** Only for nodes with several results, for example the marked objects and the scores. */
function OutputChoice({ node, outputs, item }: OutputProps) {
  const type = useFlow((flow) => stepOf(flow.graph, node)?.data.type ?? '')
  const info = useInfo(type)
  const ports = (info?.outputs ?? []).filter(({ name }) => outputs[name]?.length)
  if (ports.length < 2) return null
  const now = ports.find(({ name }) => outputs[name]?.includes(item as ResultItem))?.name
  return (
    <select
      aria-label={t('viewer.output')}
      data-tip={t('viewer.output')}
      value={now}
      onChange={(event) => choosePort(node, event.target.value)}
      className="field short max-w-36"
    >
      {ports.map(({ name, label }) => (
        <option key={name} value={name}>
          {label}
        </option>
      ))}
    </select>
  )
}
