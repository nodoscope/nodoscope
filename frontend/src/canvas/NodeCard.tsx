import { type NodeProps, NodeResizeControl, ResizeControlVariant, useUpdateNodeInternals } from '@xyflow/react'
import { ChevronDown, ChevronRight, Ellipsis, Eye } from 'lucide-react'
import { type CSSProperties, memo, useEffect, useRef, useState } from 'react'
import type { NodeChanged, NodeInfo, Param } from '../api/contracts.gen'
import { inputOf } from '../graph/catalog'
import type { Mode, StepNode } from '../graph/types'
import { count, show, t } from '../i18n'
import { collapse, select } from '../store/actions'
import { useDoing } from '../store/doing'
import { useFlow } from '../store/flow'
import { watchFailed, watchWarned } from '../store/items'
import { useInfo } from '../store/library'
import { watch } from '../store/screen'
import { useBusy, useLight, useStatus } from '../store/status'
import { useChoices } from '../store/viewer'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { lookOf, warnedOf } from '../ui/icons'
import { menuBelow } from '../ui/Menu'
import { Field } from './fields/Field'
import { nodeMenu } from './menus'
import { ClosedPorts, Ports } from './Ports'
import { Preview } from './Preview'
import { Title } from './Title'
import { approach } from './view'
import { Without } from './Without'

/** One node. It reads its state by itself, so an update during a run draws only this node again. */
export const NodeCard = memo(function NodeCard({ id, data }: NodeProps<StepNode>) {
  const info = useInfo(data.type)
  const light = useLight(id)
  const busy = useBusy(id)
  const { collapsed, mode, params } = data
  usePlacesOfPorts(id, `${collapsed} ${!!info}`)
  const usual = info?.name ?? data.type
  return (
    <div
      className="step"
      data-light={light?.state}
      data-mode={mode}
      data-collapsed={collapsed || undefined}
      aria-busy={busy}
      style={data.colour ? ({ '--tint': `var(--tint-${data.colour})` } as CSSProperties) : undefined}
    >
      <FarName id={id} text={data.title ?? usual} light={light} mode={mode} />
      <Doing light={light} />
      <header className="relative flex h-8.5 items-center gap-1.5 pr-1 pl-1.5">
        {collapsed && <ClosedPorts info={info} />}
        <button
          type="button"
          aria-label={t(collapsed ? 'node.open' : 'node.close')}
          onClick={() => collapse([id])}
          className="nodrag text-faint hover:text-ink"
        >
          {collapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
        </button>
        <Title id={id} text={data.title ?? usual} usual={usual} className="flex-1 font-semibold text-[13px]" />
        <InViewer id={id} />
        <Amount light={light} />
        <Light id={id} light={light} mode={mode} />
        <Button
          icon={Ellipsis}
          small
          look="plain"
          className="nodrag"
          tip={t('node.more')}
          onClick={(event) => {
            select([id])
            menuBelow(event.currentTarget, nodeMenu([id]), t('node.more'))
          }}
        />
        <Progress light={light} />
      </header>
      {!collapsed && (
        <>
          {info ? (
            <>
              <Ports node={id} info={info} params={params} />
              <Fields node={id} info={info} params={params} />
            </>
          ) : (
            <Missing type={data.type} id={id} />
          )}
          <Trouble id={id} light={light} />
          {info && <Preview node={id} info={info} />}
        </>
      )}
      <NodeResizeControl
        variant={ResizeControlVariant.Line}
        position="right"
        resizeDirection="horizontal"
        minWidth={200}
        maxWidth={640}
        className="border-0! w-2!"
      />
    </div>
  )
})

/**
 * The ports have other places after `look` has changed. React Flow measures a new node by itself, and it would take the
 * measure of one new node as the sign that all are ready to be shown.
 */
function usePlacesOfPorts(id: string, look: string) {
  const measure = useUpdateNodeInternals()
  const measured = useRef(look)
  useEffect(() => {
    if (measured.current === look) return
    measured.current = look
    measure(id)
  }, [id, look, measure])
}

type LightProps = { id: string; light: NodeChanged | null; mode: Mode }

/** The name and the light, for a canvas that is seen from far away. They cover the usual ones, which are too small then. */
function FarName({ id, text, light, mode }: LightProps & { text: string }) {
  const { icon: Icon, colour, spins } = lookOf(light, mode)
  return (
    <div aria-hidden="true" className="far" onDoubleClick={() => approach(id)}>
      <p>{text}</p>
      <span className={colour}>
        <Icon size="100%" className={spins ? 'animate-spin' : ''} />
      </span>
    </div>
  )
}

function Light({ id, light, mode }: LightProps) {
  const { icon: Icon, colour, text, spins } = lookOf(light, mode)
  return (
    <span
      id={`light-${id}`}
      role="img"
      aria-label={t(text)}
      data-tip={light?.text || t(text)}
      className={`shrink-0 ${colour}`}
    >
      <Icon size={15} aria-hidden="true" className={spins ? 'animate-spin' : ''} />
    </span>
  )
}

/** The node whose results are in the viewer. */
function InViewer({ id }: { id: string }) {
  const showing = useChoices((choices) => choices.showing === id)
  if (!showing) return null
  return (
    <span role="img" aria-label={t('node.viewed')} data-tip={t('node.viewed')} className="shrink-0 text-brand">
      <Eye size={14} aria-hidden="true" />
    </span>
  )
}

/** How many items are ready. A node with one item needs no number. */
function Amount({ light }: { light: NodeChanged | null }) {
  if (!light?.total || light.total < 2) return null
  const { done, total } = light
  return (
    <span className="shrink-0 text-2xs text-faint tabular-nums">
      {done === total ? show(total) : t('of', { done, total })}
    </span>
  )
}

function Progress({ light }: { light: NodeChanged | null }) {
  if (light?.state !== 'running') return null
  return (
    <span className="absolute inset-x-0 bottom-0 h-0.5 bg-line">
      <span className="block h-full bg-run transition-[width]" style={{ width: `${100 * light.share}%` }} />
    </span>
  )
}

/** Above the node, so that nothing moves when it comes and goes. It waits a moment, because most work is quick. */
function Doing({ light }: { light: NodeChanged | null }) {
  const texts = useDoing(light)
  if (!texts.length) return null
  return (
    <p className="doing">
      {texts.map((text) => (
        <span key={text}>{text}</span>
      ))}
    </p>
  )
}

function Fields({ node, info, params }: { node: string; info: NodeInfo; params: StepNode['data']['params'] }) {
  const [open, setOpen] = useState(false)
  const usual = info.params.filter((param) => !param.advanced)
  const rare = info.params.filter((param) => param.advanced)
  const changed = rare.filter((param) => params[param.name] !== undefined)
  if (!info.params.length) return null
  const field = (param: Param) => (
    <Field
      key={param.name}
      node={node}
      param={param}
      given={params[param.name]}
      together={!!param.of && inputOf(info, param.of)?.all}
    />
  )
  return (
    <div className="pb-2">
      {usual.map(field)}
      {rare.length > 0 && (
        <button
          type="button"
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          className="nodrag mx-3 my-0.5 text-faint hover:text-ink"
        >
          {t(open ? 'field.fewer' : 'field.more')}
        </button>
      )}
      {/* A changed setting never hides. */}
      {(open ? rare : changed).map(field)}
    </div>
  )
}

const PLACE = 'nodrag mx-2 mb-2'

/** Why the node can't run, why it failed, or what it warns about. */
function Trouble({ id, light }: { id: string; light: NodeChanged | null }) {
  const problem = useStatus((status) => status.check?.problems.find((each) => each.node === id))
  const shown = useStatus((status) => status.shown[id])
  const inViewer = useChoices((choices) => choices.showing === id)
  if (!light) return null
  if (light.state === 'failed') {
    const inSight = shown?.state === 'failed'
    const { failed, total } = light
    return (
      <Box
        look="bad"
        className={PLACE}
        text={(inSight && shown.message) || light.text || t('state.failed')}
        hint={inSight ? shown.hint : ''}
      >
        {inSight && shown.log && !inViewer && (
          <Button small className="mt-1.5" onClick={() => watch(id)}>
            {t('viewer.log')}
          </Button>
        )}
        {total && total > 1 && (
          <p className="mt-1 flex items-center justify-between gap-2 text-soft">
            {count('node.failed', failed, { total })}
            {!inSight && (
              <Button small tip={t('item.failed.tip')} onClick={() => void watchFailed(id)}>
                {t('item.failed')}
              </Button>
            )}
          </p>
        )}
      </Box>
    )
  }
  if (light.state === 'incomplete') {
    return (
      <Box look="warn" className={PLACE} text={light.text}>
        <Without missing={light.missing} />
      </Box>
    )
  }
  if (problem) {
    // The hint says how to do it elsewhere, and here it is only a click, above the canvas.
    const offered = ['missing_sample', 'missing_model', 'another_computer'].includes(problem.code)
    return <Box look="plain" className={PLACE} text={problem.message} hint={offered ? '' : problem.hint} />
  }
  const isDone = light.state === 'done' || light.state === 'cached'
  if (isDone && light.text) return <Box look="warn" className={PLACE} text={light.text} />
  const total = light.total ?? 0
  const warned = total > 1 ? warnedOf(light) : 0
  const amount = warned ? count('node.warned', warned, { total }) : ''
  const own = shown?.fresh && shown.said.find((each) => each.level === 'warning')
  if (own) {
    return (
      <Box look="warn" className={PLACE} text={own.text}>
        {amount && <p className="mt-1 text-soft">{amount}</p>}
      </Box>
    )
  }
  if (!amount) return null
  return (
    <Box look="warn" className={PLACE} text={amount}>
      <Button small className="mt-1.5" tip={t('item.warned.tip')} onClick={() => void watchWarned(id)}>
        {t('item.failed')}
      </Button>
    </Box>
  )
}

/** A node whose pack isn't installed. Its settings are kept. */
function Missing({ type, id }: { type: string; id: string }) {
  const wires = useFlow((flow) => flow.graph.wires)
  const ports = (side: 'source' | 'target') => {
    const handles = wires.filter((each) => each[side] === id).map((each) => each[`${side}Handle`] ?? '')
    return [...new Set(handles)].map((name) => ({ name, label: name, type: 'File' as const, models: [], help: '' }))
  }
  const info = { inputs: ports('target'), outputs: ports('source') } as unknown as NodeInfo
  return (
    <>
      <Ports node={id} info={info} params={{}} />
      <p className="px-3 pb-2 text-soft">{t('node.unknown', { type })}</p>
    </>
  )
}
