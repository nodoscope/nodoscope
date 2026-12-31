import type { Input, NodeInfo, Output, Param, WireType } from '../api/contracts.gen'
import { type Catalog, toCatalog } from './catalog'
import { connect } from './connect'
import { newStep } from './edit'
import { EMPTY, type Graph, type Port } from './types'

// A small library and small graphs for tests.

const input = (name: string, type: WireType, more: Partial<Input> = {}): Input => ({
  name,
  label: name,
  type,
  all: false,
  several: false,
  optional: false,
  picker: null,
  models: [],
  help: '',
  ...more,
})

const output = (name: string, type: WireType, expands = false): Output => ({
  name,
  label: name,
  type,
  expands,
  help: '',
})

export const param = (name: string, more: Partial<Param> = {}): Param => ({
  name,
  label: name,
  kind: 'number',
  default: null,
  help: '',
  optional: false,
  min: null,
  max: null,
  step: null,
  unit: null,
  slider: false,
  choices: [],
  lines: 1,
  of: null,
  usual: null,
  numbers: false,
  advanced: false,
  ...more,
})

const info = (id: string, name: string, category: string, more: Partial<NodeInfo>): NodeInfo => ({
  id,
  version: '1.0.0',
  name,
  category,
  help: `${name} does something.`,
  inputs: [],
  params: [],
  outputs: [],
  device: 'cpu',
  at_once: 0,
  saves: false,
  passes: false,
  learns: [],
  cite: [],
  method: [],
  story: false,
  program: null,
  program_when: '',
  function: '',
  code: '',
  ...more,
})

export const INFOS = {
  load: info('core.load_images', 'Load images', 'Input', {
    inputs: [input('source', 'File', { label: 'Images', picker: { endings: ['.png'], many: true } })],
    outputs: [output('image', 'Image')],
  }),
  threshold: info('core.threshold', 'Threshold', 'Segment', {
    inputs: [input('image', 'Image')],
    outputs: [output('labels', 'Labels')],
    params: [
      param('method', {
        kind: 'choice',
        default: 'otsu',
        choices: [
          { value: 'otsu', label: 'Otsu' },
          { value: 'li', label: 'Li' },
        ],
      }),
      param('adjust', { default: 1, min: 0.1, max: 3, step: 0.05, slider: true }),
      param('limit', { optional: true }),
    ],
  }),
  smooth: info('core.smooth', 'Smooth', 'Prepare', {
    inputs: [input('image', 'Image')],
    outputs: [output('image', 'Image')],
    params: [param('size', { default: 1, unit: 'px' })],
  }),
  leave: info('core.leave_out_overlap', 'Leave out overlapping photos', 'Prepare', {
    inputs: [input('photos', 'Image', { all: true })],
    outputs: [output('image', 'Image', true)],
  }),
  detect: info('core.detect_objects', 'Detect objects', 'Detect', {
    inputs: [input('image', 'Image'), input('model', 'Model', { models: ['detect'] })],
    outputs: [output('objects', 'Objects')],
    params: [param('score', { default: null, optional: true })],
  }),
  measure: info('core.measure_objects', 'Measure objects', 'Measure', {
    inputs: [input('labels', 'Labels'), input('image', 'Image', { optional: true })],
    outputs: [output('objects', 'Objects')],
  }),
  compare: info('core.compare_objects', 'Compare with ground truth', 'Check', {
    inputs: [input('found', 'Objects'), input('truth', 'Objects', { optional: true })],
    outputs: [output('objects', 'Objects'), output('summary', 'Table')],
  }),
  count: info('core.count_by_hand', 'Count by hand', 'Check', {
    inputs: [input('image', 'Image'), input('regions', 'Regions', { optional: true })],
    outputs: [output('objects', 'Objects'), output('counts', 'Table')],
    params: [param('points', { kind: 'points', of: 'image' })],
  }),
  plots: info('core.draw_regions', 'Draw regions by hand', 'Input', {
    inputs: [input('image', 'Image')],
    outputs: [output('regions', 'Regions')],
    params: [param('areas', { kind: 'areas', of: 'image' })],
  }),
  perPlot: info('core.count_per_region', 'Count per region', 'Measure', {
    inputs: [input('objects', 'Objects'), input('regions', 'Regions')],
    outputs: [output('regions', 'Regions'), output('objects', 'Objects')],
  }),
  table: info('core.export_table', 'Export table', 'Output', {
    inputs: [input('table', 'Table', { all: true })],
    outputs: [output('file', 'File')],
    params: [param('name', { kind: 'text', default: 'table' })],
    saves: true,
  }),
  report: info('core.report', 'Report', 'Output', {
    inputs: [
      input('tables', 'Table', { all: true, several: true, optional: true }),
      input('pictures', 'File', { all: true, several: true, optional: true }),
    ],
    outputs: [output('file', 'File')],
    params: [param('text', { kind: 'text', default: '' })],
    saves: true,
    story: true,
  }),
}

export const CATALOG: Catalog = toCatalog({
  categories: ['Input', 'Prepare', 'Segment', 'Detect', 'Measure', 'Check', 'Output'],
  nodes: Object.values(INFOS),
  accepts: {
    Image: ['Image'],
    Labels: ['Labels'],
    Objects: ['Objects', 'Regions'],
    Regions: ['Regions'],
    Table: ['Table', 'Objects', 'Regions'],
    Model: ['Model'],
    File: ['File', 'Model'],
  },
})

export function graphOf(kinds: (keyof typeof INFOS)[], wires: [string, string][] = []): Graph {
  let graph: Graph = EMPTY
  for (const [index, kind] of kinds.entries()) {
    graph = { ...graph, nodes: [...graph.nodes, newStep(graph, INFOS[kind], { x: index * 320, y: 0 })] }
  }
  for (const [from, to] of wires) graph = connect(CATALOG, graph, port(from), port(to))
  return graph
}

/** "threshold.image" */
export function port(text: string): Port {
  const [node = '', name = ''] = text.split('.')
  return { node, port: name }
}

/** Images, threshold, measure: connected. */
export const CHAIN = graphOf(
  ['load', 'threshold', 'measure'],
  [
    ['load_images.image', 'threshold.image'],
    ['threshold.labels', 'measure_objects.labels'],
    ['load_images.image', 'measure_objects.image'],
  ],
)
