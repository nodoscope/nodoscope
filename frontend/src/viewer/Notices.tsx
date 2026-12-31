import { Check, Pencil, Play } from 'lucide-react'
import type { ReactNode } from 'react'
import { Without } from '../canvas/Without'
import { ChooseFiles } from '../dialogs/ChooseFiles'
import { ProblemButton } from '../dialogs/ProblemButton'
import { drawnIn } from '../graph/catalog'
import { before } from '../graph/connect'
import { filesMissing } from '../graph/files'
import { inOrder } from '../graph/places'
import { stepOf } from '../graph/types'
import { count, t } from '../i18n'
import { start, workOn } from '../store/actions'
import { useFlow } from '../store/flow'
import { watchSome, watchWarned } from '../store/items'
import { catalog, toDraw, useInfo, useTitle } from '../store/library'
import { useReason } from '../store/reason'
import { attempt, draw, say, useScreen, watch } from '../store/screen'
import { GOOD, type Shown, useBusy, useLight, useStatus } from '../store/status'
import { useChoices } from '../store/viewer'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { warnedOf } from '../ui/icons'

const PLACE = 'mx-2 mt-2 shrink-0 last:mb-2'

type Props = {
  node: string
  shown: Shown | undefined
  /** There is a result to look at */
  found: boolean
  /** A picture says by itself that it is old, because a box above it would move it */
  picture: boolean
  /** It isn't about one of several images, but about all of them */
  ofAll: boolean
}

/** What the user should know about a result, or why there is none. */
export function Notices({ node, shown, found, picture, ofAll }: Props) {
  const light = useLight(node)
  const reason = useReason(node)
  if (shown?.state === 'failed') {
    return (
      <Box look="bad" className={PLACE} text={shown.message} hint={shown.hint}>
        {shown.log && <Log text={`${shown.message}\n\n${shown.log}`} />}
      </Box>
    )
  }
  if (!found) return <Nothing node={node} known={!!shown && !GOOD.includes(shown.state)} />
  const made = light?.state === 'done' || light?.state === 'cached' ? light.text : ''
  return (
    <>
      {reason && (
        <Box look="warn" className={PLACE} text={reason.text}>
          <Button small className="mt-1.5" onClick={() => watch(reason.node)}>
            {t('viewer.why')}
          </Button>
        </Box>
      )}
      {!shown?.fresh && !picture && <Box look="warn" className={PLACE} text={t('viewer.old')} />}
      {shown?.partial && !picture && <Box look="plain" className={PLACE} text={t('viewer.partial')} />}
      {made && <Box look="warn" className={PLACE} text={made} />}
      {shown?.fresh &&
        shown.said.map(({ level, text }) => (
          <Box key={text} look={level === 'warning' ? 'warn' : 'plain'} className={PLACE} text={text} />
        ))}
      {shown?.fresh && <Earlier node={node} ofAll={ofAll} />}
    </>
  )
}

/** Whoever looks at the last result would not hear of a warning that a node before it has. */
function Earlier({ node, ofAll }: { node: string; ofAll: boolean }) {
  const graph = useFlow((flow) => flow.graph)
  const needed = before(graph, node)
  const earlier = inOrder(graph.nodes).filter(({ id }) => id !== node && needed.has(id))
  return (
    <div className="max-h-48 shrink-0 overflow-y-auto empty:hidden">
      {earlier.map(({ id }) => (
        <Warnings key={id} node={id} ofAll={ofAll} />
      ))}
    </div>
  )
}

function Warnings({ node, ofAll }: { node: string; ofAll: boolean }) {
  const light = useLight(node)
  const shown = useStatus((status) => status.shown[node])
  const title = useTitle(node) ?? ''
  const total = light?.total ?? 0
  if (ofAll && total > 1) {
    const warned = warnedOf(light)
    const show = () => {
      watch(node)
      void watchWarned(node)
    }
    return (
      warned > 0 && (
        <Box look="warn" className={PLACE} text={count('viewer.warned', warned, { node: title, total })}>
          <Button small className="mt-1.5" tip={t('item.warned.tip')} onClick={show}>
            {t('item.failed')}
          </Button>
        </Box>
      )
    )
  }
  const goThere = () => {
    useChoices.setState({ full: false })
    workOn(node)
  }
  const warnings = shown?.fresh ? shown.said.filter(({ level }) => level === 'warning') : []
  return warnings.map(({ text }) => (
    <Box key={text} look="warn" className={PLACE} text={t('viewer.earlier', { node: title, text })}>
      <Button small className="mt-1.5" onClick={goThere}>
        {t('node.goTo')}
      </Button>
    </Box>
  ))
}

type NothingProps = {
  node: string
  /** There can still be something for the watched item. Otherwise, the node is ready and has nothing */
  known: boolean
  /** If only a run is missing: what to say, and a button for it */
  text?: string
  children?: ReactNode
}

/** Why there is nothing to see, and what the user can do about it. */
export function Nothing({ node, known, text, children }: NothingProps) {
  const light = useLight(node)
  const busy = useBusy(node)
  const reason = useReason(node)
  const problem = useStatus((status) => status.check?.problems.find((each) => each.node === node))
  const mode = useFlow((flow) => stepOf(flow.graph, node)?.data.mode)
  const port = useFlow((flow) => filesMissing(catalog(), flow.graph).find((each) => each.node === node)?.port)
  const state = light?.state
  if (mode === 'mute' || mode === 'bypass') return <Empty text={t(`viewer.${mode}`)} />
  if (state === 'muted') return <Empty text={t('viewer.mute.before')} />
  if (state === 'open') return <Undrawn node={node} text={light?.text ?? ''} />
  if (busy || state === 'running' || state === 'waiting') return <Empty text={t('viewer.soon')} />
  if (state === 'incomplete') {
    return (
      <Empty text={light?.text ?? ''}>
        <Without missing={light?.missing ?? []} />
      </Empty>
    )
  }
  if (reason) {
    return (
      <Empty text={reason.text}>
        <Button onClick={() => watch(reason.node)}>{t('viewer.why')}</Button>
      </Empty>
    )
  }
  if (state === 'blocked') {
    const text = problem?.message ?? light?.text ?? ''
    if (!port) return <Empty text={text} hint={problem?.hint} />
    return (
      <Empty text={text}>
        <ChooseFiles node={node} port={port} />
      </Empty>
    )
  }
  // For example, only some of the images have outlines that somebody drew by hand.
  if (!known && state && state !== 'stale') {
    return (
      <Empty text={t('viewer.notThis')}>
        <Button onClick={() => void watchSome(node)}>{t('viewer.notThis.go')}</Button>
      </Empty>
    )
  }
  return (
    <Empty text={text ?? t('viewer.nothing')}>
      {children ?? (
        <Button icon={Play} onClick={() => void start({ to: node })}>
          {t('run.to')}
        </Button>
      )}
    </Empty>
  )
}

/** Somebody still has to draw something, for this node or for one before it. */
function Undrawn({ node, text }: { node: string; text: string }) {
  const lights = useStatus((status) => status.check?.lights ?? NO_LIGHTS)
  const first = useFlow((flow) => toDraw(flow.graph, lights, before(flow.graph, node)))
  return (
    <Empty text={text}>
      {first === node && <DrawButton node={node} look="main" />}
      {first && first !== node && <Button onClick={() => watch(first)}>{t('viewer.why')}</Button>}
    </Empty>
  )
}

const NO_LIGHTS = {}

/** To what the user draws for this node, and back. Nothing for a node without such a setting. */
export function DrawButton({ node, ...rest }: { node: string; look?: 'main'; small?: boolean }) {
  const param = drawnIn(useInfo(useFlow((flow) => stepOf(flow.graph, node)?.data.type ?? '')))
  const drawing = useScreen((screen) => screen.drawing)
  if (!param) return null
  if (drawing) {
    return (
      <Button {...rest} icon={Check} look="main" onClick={() => useScreen.setState({ drawing: false })}>
        {t('draw.done')}
      </Button>
    )
  }
  return (
    <Button icon={Pencil} onClick={() => draw(node)} {...rest}>
      {t(param.kind === 'areas' ? 'draw.areas' : 'draw.points')}
    </Button>
  )
}

export const Empty = ({ text, hint, children }: { text: string; hint?: string; children?: ReactNode }) => (
  <div className="flex flex-col items-start gap-3 p-4 text-soft">
    <div>
      <p>{text}</p>
      {hint && <p className="text-faint">{hint}</p>}
    </div>
    {children}
  </div>
)

/** That a picture is old or partial, in its toolbar. So the picture stays where it is while the user tries settings. */
export function Age({ node }: { node: string }) {
  const fresh = useStatus((status) => status.shown[node]?.fresh ?? true)
  const partial = useStatus((status) => !!status.shown[node]?.partial)
  if (fresh && !partial) return null
  const [text, tip] = fresh ? [t('preview.partial'), t('viewer.partial')] : [t('preview.old'), t('viewer.old')]
  return (
    <span
      role="status"
      data-tip={tip}
      className={`ml-auto truncate rounded-full border px-2 text-2xs leading-4.5 ${fresh ? 'border-line bg-field' : 'border-stale/50 bg-stale/10'}`}
    >
      {text}
    </span>
  )
}

/** For somebody who can help. The message above is for the user. */
function Log({ text }: { text: string }) {
  const copy = () =>
    attempt(async () => {
      await navigator.clipboard.writeText(text)
      say('good', t('copied'))
    })
  return (
    <details className="mt-1.5">
      <summary className="text-soft hover:text-ink">{t('viewer.log')}</summary>
      <pre className="mt-1 max-h-52 overflow-auto rounded bg-field p-2 text-2xs">{text}</pre>
      <div className="mt-1.5 mb-1 flex flex-wrap gap-1.5">
        <Button small onClick={() => void copy()}>
          {t('copy')}
        </Button>
        <ProblemButton small />
      </div>
    </details>
  )
}
