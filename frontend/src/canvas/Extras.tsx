import {
  BaseEdge,
  EdgeLabelRenderer,
  type EdgeProps,
  getBezierPath,
  type NodeProps,
  NodeResizeControl,
} from '@xyflow/react'
import { Plus, Trash2 } from 'lucide-react'
import { type CSSProperties, memo, useEffect, useRef, useState } from 'react'
import { outputOf } from '../graph/catalog'
import { type FlowWire, type FrameNode, type NoteNode, stepOf } from '../graph/types'
import { t } from '../i18n'
import { openSearch, removeWire, setText } from '../store/actions'
import { useFlow } from '../store/flow'
import { useLibrary } from '../store/library'
import { Button } from '../ui/Button'
import { typeColour } from '../ui/icons'
import { Title } from './Title'
import { approach, focusNode } from './view'

const tint = (colour: string | null) => (colour ? ({ '--tint': `var(--tint-${colour})` } as CSSProperties) : undefined)

const Corner = ({ width, height }: { width: number; height: number }) => (
  <NodeResizeControl minWidth={width} minHeight={height} className="border-0! bg-transparent!" autoScale={false}>
    <span className="corner" />
  </NodeResizeControl>
)

/** A box behind nodes that belong together. Only its title can be taken, so the canvas can be moved inside it. */
export const Frame = memo(function Frame({ id, data }: NodeProps<FrameNode>) {
  return (
    <div className="frame" style={tint(data.colour)}>
      <div className="pointer-events-auto flex h-9 cursor-move items-center px-3">
        <Title id={id} text={data.title} className="frame-title" />
      </div>
      <div className="pointer-events-auto absolute right-0 bottom-0 size-4">
        <Corner width={160} height={80} />
      </div>
    </div>
  )
})

/** Words for whoever opens the workflow. */
export const Sticky = memo(function Sticky({ id, data, selected }: NodeProps<NoteNode>) {
  const [typed, setTyped] = useState<string | null>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const fresh = useRef(selected && !data.text) // a new note waits for its text
  useEffect(() => {
    if (fresh.current) setTyped('')
    fresh.current = false
  }, [])
  useEffect(() => {
    if (typed === null || document.activeElement === field.current) return
    field.current?.focus()
    approach(id)
  }, [id, typed])
  const finish = () => {
    if (typed !== null && typed !== data.text) setText(id, typed)
    setTyped(null)
  }
  return (
    <div className="note text-[13px]" style={tint(data.colour)}>
      {typed === null ? (
        // biome-ignore lint/a11y/noStaticElementInteractions: the menu of the note has "Edit" too
        <div
          id={`title-${id}`}
          data-title={id}
          onDoubleClick={() => setTyped(data.text)}
          className="h-full overflow-hidden whitespace-pre-wrap break-words px-3 py-2"
        >
          {data.text || <span className="text-faint">{t('note.empty')}</span>}
        </div>
      ) : (
        <textarea
          ref={field}
          aria-label={t('note.label')}
          value={typed}
          placeholder={t('note.empty')}
          onChange={(event) => setTyped(event.target.value)}
          onBlur={finish}
          onKeyDown={(event) => {
            event.stopPropagation()
            if (event.key === 'Escape') focusNode(id) // which ends the typing
          }}
          className="nodrag nopan nowheel size-full resize-none bg-transparent px-3 py-2 outline-none"
        />
      )}
      <Corner width={120} height={60} />
    </div>
  )
})

export const WireLine = memo(function WireLine(props: EdgeProps<FlowWire>) {
  const { id, source, sourceHandleId, selected } = props
  const kind = useFlow((flow) => stepOf(flow.graph, source)?.data.type)
  const type = useLibrary((library) => outputOf(library.catalog.byId.get(kind ?? ''), sourceHandleId ?? '')?.type)
  const [path, x, y] = getBezierPath(props)
  return (
    <g style={type ? ({ '--type': typeColour(type) } as CSSProperties) : undefined}>
      <path d={path} className="rim" />
      <BaseEdge id={id} path={path} interactionWidth={22} />
      {selected && (
        <EdgeLabelRenderer>
          <div
            className="nodrag nopan pointer-events-auto absolute flex gap-0.5 rounded-lg border border-line bg-panel p-0.5 shadow-pop"
            style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px)` }}
          >
            <Button
              icon={Plus}
              small
              look="plain"
              tip={t('wire.insert')}
              onClick={({ clientX, clientY }) => openSearch({ at: { x: clientX, y: clientY }, into: id })}
            />
            <Button icon={Trash2} small look="plain" tip={t('wire.remove')} onClick={() => removeWire(id)} />
          </div>
        </EdgeLabelRenderer>
      )}
    </g>
  )
})
