import { Handle, Position } from '@xyflow/react'
import type { CSSProperties } from 'react'
import type { Input, NodeInfo, Output, WireType } from '../api/contracts.gen'
import type { Params } from '../graph/types'
import { t } from '../i18n'
import { useFlow } from '../store/flow'
import { TYPE_ICON, typeColour, typeInk } from '../ui/icons'
import { FilesField } from './fields/FilesField'
import { ModelField } from './fields/ModelField'
import { type Side, useFits } from './wiring'

const colour = (type: WireType) => ({ '--type': typeColour(type) }) as CSSProperties
const takesSeveral = (port: Input | Output): boolean => 'several' in port && port.several

function Plug({ node, port, side, wired }: { node: string; port: Input | Output; side: Side; wired: boolean }) {
  return (
    <Handle
      id={port.name}
      type={side === 'input' ? 'target' : 'source'}
      position={side === 'input' ? Position.Left : Position.Right}
      className="port"
      role="img"
      style={colour(port.type)}
      data-empty={!wired}
      data-several={takesSeveral(port)}
      data-fits={useFits(node, port.name, side)}
      aria-label={t(side === 'input' ? 'port.input' : 'port.output', { name: port.label, type: port.type })}
    />
  )
}

function Label({ port, needed }: { port: Input | Output; needed?: boolean }) {
  const Icon = TYPE_ICON[port.type]
  const more = takesSeveral(port) ? [t('port.several')] : []
  const tip = [t('port.type', { type: port.type }), ...more, port.help].filter(Boolean).join('\n')
  return (
    <span data-tip={tip} className="port-name flex min-w-0 items-center gap-1">
      <Icon size={12} aria-hidden="true" style={{ color: typeInk(port.type) }} className="shrink-0" />
      <span className="truncate">{port.label}</span>
      {needed && (
        <span className="text-stale" title={t('port.needed')}>
          *
        </span>
      )}
    </span>
  )
}

/** Names of the inputs that have a wire, joined to one text so that a node is drawn again only if it changes. */
const useWired = (node: string): string[] =>
  useFlow((flow) =>
    flow.graph.wires
      .filter((each) => each.target === node)
      .map((each) => each.targetHandle)
      .join(' '),
  ).split(' ')

const useUsed = (node: string): string[] =>
  useFlow((flow) =>
    flow.graph.wires
      .filter((each) => each.source === node)
      .map((each) => each.sourceHandle)
      .join(' '),
  ).split(' ')

/** Inputs on the left, outputs on the right. */
export function Ports({ node, info, params }: { node: string; info: NodeInfo; params: Params }) {
  const [wired, used] = [useWired(node), useUsed(node)]
  const rows = Array.from({ length: Math.max(info.inputs.length, info.outputs.length) }, (_, row) => row)
  return (
    <div className="py-1.5">
      {rows.map((row) => {
        const [input, output] = [info.inputs[row], info.outputs[row]]
        const has = !!input && wired.includes(input.name)
        const chosen = !!(input?.picker || input?.models.length) && params[input.name] !== undefined
        return (
          <div key={`${input?.name} ${output?.name}`}>
            <div className="relative flex h-6 items-center justify-between gap-3 px-3">
              {input ? (
                <>
                  <Plug node={node} port={input} side="input" wired={has} />
                  <Label port={input} needed={!input.optional && !has && !chosen} />
                </>
              ) : (
                <span />
              )}
              {output && (
                <>
                  <Label port={output} />
                  <Plug node={node} port={output} side="output" wired={used.includes(output.name)} />
                </>
              )}
            </div>
            {input?.picker && !has && <FilesField node={node} port={input} value={params[input.name]} />}
            {!!input?.models.length && !has && <ModelField node={node} port={input} value={params[input.name]} />}
          </div>
        )
      })}
    </div>
  )
}

/** On a collapsed node all wires lead to the same two points. */
export function ClosedPorts({ info }: { info: NodeInfo | undefined }) {
  const place = (list: (Input | Output)[], side: Side) =>
    list.map((port, index) => (
      <Handle
        key={port.name}
        id={port.name}
        type={side === 'input' ? 'target' : 'source'}
        position={side === 'input' ? Position.Left : Position.Right}
        className="port"
        style={{ ...colour(port.type), opacity: index ? 0 : 1 }}
      />
    ))
  return (
    <>
      {place(info?.inputs ?? [], 'input')}
      {place(info?.outputs ?? [], 'output')}
    </>
  )
}
