import { readdirSync, readFileSync } from 'node:fs'
import { describe, expect, test } from 'vitest'
import type { NodeState, Raster, ResultItem, Workflow } from '../api/contracts.gen'
import { type Catalog, freeName, toCatalog } from './catalog'
import { fromText, paste, toText } from './clipboard'
import { after, before, connect, matching, originOf, portFor, possibleFor, whyNot } from './connect'
import { toGraph, toWorkflow, withoutLooks } from './convert'
import {
  add,
  changeSteps,
  looseWires,
  newFrame,
  newNote,
  newStep,
  remove,
  selectedIds,
  setParam,
  setText,
  toggleCollapsed,
  toggleMode,
} from './edit'
import { behind, inOrder, insideOf, inTheWay, nearest, neighbourOf } from './places'
import { search } from './search'
import { countedIn, imageBelow, mostTelling } from './shown'
import { signatures } from './signature'
import { CATALOG, CHAIN, graphOf, INFOS, port } from './testing'
import { tidy } from './tidy'
import { EMPTY, type FlowNode, type Graph, isFrame, isStep, STEP_WIDTH, stepOf, wire } from './types'

const FOLDER = '../packages/nodoscope/src/nodoscope/templates'
const TEMPLATES = readdirSync(FOLDER, { recursive: true, encoding: 'utf8' })
  .filter((name) => name.endsWith('.json'))
  .map((name) => [name, JSON.parse(readFileSync(`${FOLDER}/${name}`, 'utf8')) as Workflow] as const)
const template = Object.fromEntries(TEMPLATES)['count-nuclei.nodoscope.json'] as Workflow

describe('files', () => {
  test.each(TEMPLATES)('%s survives being opened and saved', (_, template) => {
    const again = toWorkflow(toGraph(template))
    // "ui" is written for every node, because every node has a place.
    expect(again.wires).toEqual(template.wires)
    expect(again.notes).toEqual(template.notes)
    expect(again.requires).toEqual(template.requires)
    expect(Object.keys(again.nodes ?? {})).toEqual(Object.keys(template.nodes ?? {}))
    for (const [id, use] of Object.entries(template.nodes ?? {})) {
      const { x, y } = use.ui ?? {}
      expect(again.nodes?.[id]).toEqual({ ...use, ui: { x, y } })
    }
    expect(toWorkflow(toGraph(again))).toEqual(again)
  })

  test.each(TEMPLATES)(
    '%s is tidy: every node stands in one frame, and nothing covers anything else',
    (_, template) => {
      type Place = { x: number; y: number; width: number; height: number }
      const places = (list: { ui?: object }[] = []) => list.map((each) => each.ui as Place)
      const frames = places(template.groups)
      const notes = places(template.notes)
      const steps = places(Object.values(template.nodes ?? {})).map(({ x, y }) => ({
        x,
        y,
        width: STEP_WIDTH,
        height: 60,
      }))
      const apart = (a: Place, b: Place) =>
        a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y
      const inside = (a: Place, b: Place) =>
        a.x >= b.x && a.y >= b.y && a.x + a.width <= b.x + b.width && a.y + a.height <= b.y + b.height
      for (const list of [frames, [...notes, ...steps]]) {
        for (const one of list) expect(list.filter((other) => other !== one && !apart(one, other))).toEqual([])
      }
      for (const step of steps) expect(frames.filter((frame) => inside(step, frame))).toHaveLength(1)
      for (const note of notes) expect(frames.filter((it) => !apart(note, it) && !inside(note, it))).toEqual([])
    },
  )

  test('mode, title, colour, size and frames are kept', () => {
    const flow: Workflow = {
      nodoscope: 1,
      name: 'A',
      nodes: {
        a: {
          type: 'core.smooth',
          version: '1.0.0',
          mode: 'mute',
          title: 'Soft',
          ui: { x: 1, y: 2, width: 300, colour: 'red', collapsed: true },
        },
      },
      wires: [],
      groups: [{ title: 'All', ui: { x: 0, y: 0, width: 400, height: 300, colour: 'blue' } }],
    }
    expect(toWorkflow(toGraph(flow))).toEqual(flow)
  })

  test('moving a node changes nothing that has to be checked again', () => {
    const moved = { ...CHAIN, nodes: CHAIN.nodes.map((node) => ({ ...node, position: { x: 9, y: 9 } })) }
    expect(withoutLooks(moved)).toEqual(withoutLooks(CHAIN))
    expect(withoutLooks(setParam(CHAIN, 'threshold', INFOS.threshold, 'adjust', 2))).not.toEqual(withoutLooks(CHAIN))
  })
})

describe('names', () => {
  test('are short, and free', () => {
    expect(freeName('threshold', new Set())).toBe('threshold')
    expect(freeName('threshold', new Set(['threshold', 'threshold_2']))).toBe('threshold_3')
    expect(freeName('threshold_2', new Set(['threshold']))).toBe('threshold_2')
    expect(freeName('a b/c', new Set())).toBe('a_b_c')
    expect(freeName('x'.repeat(60), new Set(['x'.repeat(34)])).length).toBeLessThanOrEqual(40)
  })
})

describe('wires', () => {
  const graph = graphOf(['load', 'threshold', 'smooth', 'measure'])

  test('connect ports of matching types', () => {
    expect(whyNot(CATALOG, graph, port('load_images.image'), port('threshold.image'))).toBeNull()
    expect(whyNot(CATALOG, graph, port('threshold.labels'), port('smooth.image'))).toBe('type')
    expect(whyNot(CATALOG, graph, port('threshold.labels'), port('nobody.image'))).toBe('unknown')
  })

  test('take objects where a table is needed, and not the other way round', () => {
    const both = graphOf(['measure', 'table', 'compare'])
    expect(whyNot(CATALOG, both, port('measure_objects.objects'), port('export_table.table'))).toBeNull()
    expect(whyNot(CATALOG, both, port('compare_objects.summary'), port('compare_objects.found'))).toBe('type')
  })

  test('never make a circle', () => {
    const two = connect(CATALOG, graphOf(['smooth', 'smooth']), port('smooth.image'), port('smooth_2.image'))
    expect(whyNot(CATALOG, two, port('smooth_2.image'), port('smooth.image'))).toBe('loop')
    expect(whyNot(CATALOG, two, port('smooth.image'), port('smooth.image'))).toBe('loop')
  })

  test('a new wire takes the place of the old one', () => {
    const { wires } = connect(CATALOG, CHAIN, port('smooth.image'), port('threshold.image'))
    expect(wires).toHaveLength(CHAIN.wires.length)
    expect(wires.filter((each) => each.target === 'threshold').map((each) => each.source)).toEqual(['smooth'])
  })

  test('join others at an input that takes several', () => {
    const two = graphOf(
      ['measure', 'compare', 'report'],
      [
        ['measure_objects.objects', 'report.tables'],
        ['compare_objects.summary', 'report.tables'],
      ],
    )
    const tables = (graph: Graph) => graph.wires.map((each) => `${each.source}.${each.sourceHandle}`)
    expect(tables(two)).toEqual(['measure_objects.objects', 'compare_objects.summary'])
    // The same once more changes nothing, not even the order.
    expect(tables(connect(CATALOG, two, port('measure_objects.objects'), port('report.tables')))).toEqual(tables(two))
    // One that comes instead of another one gets its place.
    const first = two.wires[0]?.id
    const other = connect(CATALOG, two, port('compare_objects.objects'), port('report.tables'), first)
    expect(tables(other)).toEqual(['compare_objects.objects', 'compare_objects.summary'])
    const same = connect(CATALOG, two, port('compare_objects.summary'), port('report.tables'), first)
    expect(tables(same)).toEqual(['compare_objects.summary'])
    // It always has room, so it comes before an input that has its wire.
    expect(portFor(CATALOG, two, port('compare_objects.objects'), 'output', 'report')).toEqual(port('report.tables'))
  })

  test('that are moved to another input leave the old one', () => {
    const wires = CHAIN.wires.filter((each) => each.targetHandle !== 'image' || each.target !== 'measure_objects')
    const [old] = wires.filter((each) => each.target === 'threshold')
    const moved = connect(
      CATALOG,
      { ...CHAIN, wires },
      port('load_images.image'),
      port('measure_objects.image'),
      old?.id,
    )
    expect(moved.wires.map((each) => `${each.target}.${each.targetHandle}`)).toEqual([
      'measure_objects.image',
      'measure_objects.labels',
    ])
  })

  test('dropped on a node find the port that is still free', () => {
    const loose = { ...CHAIN, wires: CHAIN.wires.filter((each) => each.targetHandle !== 'image') }
    expect(portFor(CATALOG, loose, port('load_images.image'), 'output', 'measure_objects')).toEqual(
      port('measure_objects.image'),
    )
    expect(portFor(CATALOG, CHAIN, port('threshold.image'), 'input', 'load_images')).toEqual(port('load_images.image'))
    expect(portFor(CATALOG, CHAIN, port('threshold.labels'), 'output', 'threshold')).toBeNull()
  })

  test('know which new nodes fit', () => {
    expect(matching(CATALOG, INFOS.measure, 'Image', 'output')).toBe('image')
    expect(matching(CATALOG, INFOS.table, 'Objects', 'output')).toBe('table')
    expect(matching(CATALOG, INFOS.load, 'Image', 'input')).toBe('image')
    expect(matching(CATALOG, INFOS.load, 'Image', 'output')).toBeNull()
  })

  test('can be made from a list of everything that an input can get', () => {
    const chain = connect(CATALOG, graph, port('load_images.image'), port('smooth.image'))
    const wanted = (input: string) => possibleFor(CATALOG, chain, port(input)).map(({ node }) => node)
    expect(wanted('threshold.image')).toEqual(['load_images', 'smooth'])
    expect(wanted('smooth.image')).toEqual(['load_images']) // not itself
    expect(wanted('load_images.source')).toEqual([])
  })

  test('know what is before and after a node', () => {
    expect([...before(CHAIN, 'threshold')].sort()).toEqual(['load_images', 'threshold'])
    expect([...after(CHAIN, 'threshold')].sort()).toEqual(['measure_objects', 'threshold'])
  })

  test('go through nodes that are bypassed, to what an input gets in the end', () => {
    const long = graphOf(
      ['load', 'smooth', 'threshold', 'measure'],
      [
        ['load_images.image', 'smooth.image'],
        ['smooth.image', 'threshold.image'],
        ['threshold.labels', 'measure_objects.labels'],
        ['smooth.image', 'measure_objects.image'],
      ],
    )
    const bypassed = toggleMode(long, ['smooth'], 'bypass')
    expect(originOf(CATALOG, long, port('measure_objects.image'))).toEqual(port('smooth.image'))
    expect(originOf(CATALOG, bypassed, port('measure_objects.image'))).toEqual(port('load_images.image'))
    expect(originOf(CATALOG, bypassed, port('threshold.image'))).toEqual(port('load_images.image'))
    // A threshold gets no labels that it could hand on.
    const none = toggleMode(long, ['threshold'], 'bypass')
    expect(originOf(CATALOG, none, port('measure_objects.labels'))).toBe(null)
    expect(originOf(CATALOG, long, port('load_images.source'))).toBe(null)
    // In a file from somebody else there may be a circle.
    const circle = {
      ...bypassed,
      wires: [...bypassed.wires.slice(1), wire(port('smooth.image'), port('smooth.image'))],
    }
    expect(originOf(CATALOG, circle, port('threshold.image'))).toBe(null)
  })

  test('go through a node that waits for somebody who counts, if it only makes its input better', () => {
    const graph = graphOf(
      ['load', 'smooth', 'threshold'],
      [
        ['load_images.image', 'smooth.image'],
        ['smooth.image', 'threshold.image'],
      ],
    )
    const passing = toCatalog({
      ...CATALOG,
      nodes: CATALOG.nodes.map((each) => ({ ...each, passes: each.id === 'core.smooth' })),
    })
    const from = (catalog: Catalog, state: NodeState) =>
      originOf(catalog, graph, port('threshold.image'), { smooth: { state } })
    expect(from(passing, 'open')).toEqual(port('load_images.image'))
    expect(from(passing, 'done')).toEqual(port('smooth.image'))
    expect(from(CATALOG, 'open')).toEqual(port('smooth.image')) // and nothing comes out of it
    expect(originOf(passing, graph, port('threshold.image'))).toEqual(port('smooth.image'))
  })

  test('to ports that are gone can be found', () => {
    const broken = connect(CATALOG, CHAIN, port('threshold.mask'), port('measure_objects.image'))
    expect(looseWires(broken, CATALOG)).toEqual(['threshold.mask→measure_objects.image'])
    expect(looseWires(CHAIN, CATALOG)).toEqual([])
  })
})

describe('edits', () => {
  test('a new node is selected alone', () => {
    const graph = add(CHAIN, [newStep(CHAIN, INFOS.threshold, { x: 10.4, y: 5 })])
    expect(selectedIds(graph)).toEqual(['threshold_2'])
    expect(graph.nodes.at(-1)?.position).toEqual({ x: 10, y: 5 })
  })

  test('a setting with its default is not written', () => {
    const changed = setParam(CHAIN, 'threshold', INFOS.threshold, 'adjust', 0.5)
    expect(stepOf(changed, 'threshold')?.data.params).toEqual({ adjust: 0.5 })
    expect(stepOf(setParam(changed, 'threshold', INFOS.threshold, 'adjust', 1), 'threshold')?.data.params).toEqual({})
    const emptied = setParam(CHAIN, 'threshold', INFOS.threshold, 'limit', null)
    expect(stepOf(emptied, 'threshold')?.data.params).toEqual({})
    const chosen = setParam(CHAIN, 'load_images', INFOS.load, 'source', 'a/*.png')
    expect(stepOf(chosen, 'load_images')?.data.params).toEqual({ source: 'a/*.png' })
    expect(stepOf(setParam(chosen, 'load_images', INFOS.load, 'source', null), 'load_images')?.data.params).toEqual({})
  })

  test('mute and collapse go back when all nodes have them', () => {
    const one = toggleMode(CHAIN, ['threshold'], 'mute')
    const all = toggleMode(one, ['threshold', 'measure_objects'], 'mute')
    expect(stepOf(all, 'threshold')?.data.mode).toBe('mute')
    expect(stepOf(all, 'measure_objects')?.data.mode).toBe('mute')
    expect(stepOf(toggleMode(all, ['threshold', 'measure_objects'], 'mute'), 'threshold')?.data.mode).toBe('run')
    expect(stepOf(toggleMode(all, ['threshold'], 'bypass'), 'threshold')?.data.mode).toBe('bypass')
    expect(stepOf(toggleCollapsed(CHAIN, ['threshold']), 'threshold')?.data.collapsed).toBe(true)
  })

  test('removing a node removes its wires', () => {
    const rest = remove(CHAIN, ['threshold'])
    expect(rest.nodes.map((node) => node.id)).toEqual(['load_images', 'measure_objects'])
    expect(rest.wires.map((each) => each.id)).toEqual(['load_images.image→measure_objects.image'])
    expect(remove(CHAIN, [], ['load_images.image→threshold.image']).wires).toHaveLength(2)
  })

  test('an empty title gives the usual name back', () => {
    const named = setText(CHAIN, 'threshold', 'Find nuclei')
    expect(stepOf(named, 'threshold')?.data.title).toBe('Find nuclei')
    expect(stepOf(setText(named, 'threshold', '  '), 'threshold')?.data.title).toBeNull()
  })

  test('a frame goes around the selected nodes and holds them', () => {
    const frame = newFrame(CHAIN, 'Find', ['load_images', 'threshold'], { x: 0, y: 0 })
    const graph = add(CHAIN, [frame])
    const drawn = graph.nodes.filter(isFrame)
    expect(drawn).toHaveLength(1)
    expect(insideOf(drawn[0]!, graph.nodes)).toEqual(['load_images', 'threshold'])
    expect(graph.nodes[0]?.type).toBe('frame') // behind everything else
    expect(newNote(add(graph, [newNote(graph, { x: 0, y: 0 })]), { x: 0, y: 0 }).id).toBe('note:2')
  })
})

describe('places', () => {
  /** Two rows: load, threshold and measure above, compare and table below. */
  const rows = graphOf(['load', 'threshold', 'measure', 'compare', 'table'])
  const nodes = rows.nodes.map((node, index) =>
    index < 3 ? node : { ...node, position: { x: (index - 2) * 320 + 30, y: 500 } },
  )
  const from = (id: string) =>
    ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].map((key) => neighbourOf(nodes, id, key))

  test('the arrow keys go to the next node in their direction', () => {
    expect(from('load_images')).toEqual([null, 'threshold', null, 'compare_objects'])
    expect(from('threshold')).toEqual(['load_images', 'measure_objects', null, 'compare_objects'])
    expect(from('export_table')).toEqual(['compare_objects', null, 'measure_objects', null])
    expect(neighbourOf(nodes, 'threshold', 'Enter')).toBeNull()
    expect(neighbourOf(nodes, 'gone', 'ArrowLeft')).toBeNull()
  })

  test('the nearest node takes the place of one that is gone', () => {
    const { position } = nodes[4]!
    expect(nearest(nodes, position)?.id).toBe('export_table')
    expect(nearest(nodes.slice(0, 4), position)?.id).toBe('compare_objects')
    expect(nearest([], position)).toBeUndefined()
  })

  test('nodes are read from left to right', () => {
    const [first, ...others] = nodes
    expect(inOrder([...others, first!]).map((node) => node.id)).toEqual([
      'load_images',
      'threshold',
      'compare_objects',
      'measure_objects',
      'export_table',
    ])
  })
})

test('regions are shown with what was counted in them', () => {
  const result = (type: string, id: string, count: number | null) => ({
    type,
    id,
    rows: count === null ? null : { count },
  })
  const [plots, trees] = [result('Regions', 'plots', 6), result('Objects', 'trees', 423)]
  const inside = (item: object, ...outputs: object[]) =>
    countedIn(item as ResultItem, { one: outputs, two: [trees] } as unknown as Parameters<typeof countedIn>[1])
  expect(inside(plots, plots)).toEqual({ id: 'trees', count: 423 })
  expect(inside(trees, plots)).toBeNull() // the trees by themselves
  expect(countedIn(plots as ResultItem, { one: [plots as ResultItem] })).toBeNull() // plots that nobody has counted in
})

describe('the node that the viewer shows if nobody has chosen one', () => {
  const graph = graphOf(['load', 'threshold', 'measure', 'compare', 'table'])
  const having = (...ports: string[]) => ({ outputs: Object.fromEntries(ports.map((name) => [name, [{ id: name }]])) })
  const best = (shown: object) => mostTelling(CATALOG, graph, shown as Parameters<typeof mostTelling>[2])

  test('is the last one with objects, or else with labels, or else with an image', () => {
    const [image, labels, objects] = [having('image'), having('labels'), having('objects')]
    expect(best({ load_images: image, threshold: labels, measure_objects: objects })).toBe('measure_objects')
    expect(best({ load_images: image, threshold: labels, export_table: having('file') })).toBe('threshold')
    expect(best({ load_images: image, export_table: having('file') })).toBe('load_images')
    expect(best({ export_table: having('file') })).toBe('export_table')
    expect(best({})).toBe('load_images') // where everything begins
  })

  test('is one that compares several plots, wherever it is on the canvas', () => {
    const wires: [string, string][] = [
      ['load_images.image', 'threshold.image'],
      ['threshold.labels', 'measure_objects.labels'],
      ['measure_objects.objects', 'count_per_region.objects'],
      ['draw_regions.regions', 'count_per_region.regions'],
    ]
    const all = graphOf(['perPlot', 'load', 'threshold', 'measure', 'plots'], wires)
    const rows = (type: string, count: number) => ({ outputs: { [type]: [{ rows: { count } }] } })
    const found = (drawn: number) => {
      const regions = rows('regions', drawn)
      const shown = { measure_objects: rows('objects', 9), draw_regions: regions, count_per_region: regions }
      return mostTelling(CATALOG, all, shown as unknown as Parameters<typeof mostTelling>[2])
    }
    expect(found(6)).toBe('count_per_region')
    expect(found(1)).toBe('measure_objects')
  })

  test("isn't one that has marked the objects of other images only", () => {
    const { outputs } = having('summary')
    const compared = { outputs: { objects: [], ...outputs } }
    expect(best({ load_images: having('image'), compare_objects: compared })).toBe('load_images')
    expect(best({ compare_objects: compared, export_table: { outputs: { file: [] } } })).toBe('compare_objects')
  })
})

describe('the image below the results', () => {
  const size = { width: 40, height: 30, dtype: 'uint16' }
  const image = (id: string, more: object = {}) => ({
    outputs: { image: [{ id, type: 'Image' as const, name: '', raster: { ...size, ...more }, rows: null }] },
  })
  const graph = graphOf(
    ['load', 'smooth', 'threshold', 'measure', 'compare'],
    [
      ['load_images.image', 'smooth.image'],
      ['smooth.image', 'threshold.image'],
      ['threshold.labels', 'measure_objects.labels'],
    ],
  )
  const below = (shown: object, node = 'measure_objects') =>
    imageBelow(graph, shown as Parameters<typeof imageBelow>[1], node, size as Raster)?.item.id

  test('is the nearest one of the same size', () => {
    expect(below({ load_images: image('a'), smooth: image('b') })).toBe('b')
    expect(below({ load_images: image('a'), smooth: image('b', { width: 20 }) })).toBe('a')
    expect(below({ load_images: image('a', { height: 9 }) })).toBeUndefined()
    expect(below({ load_images: image('a') }, 'compare_objects')).toBe('a') // nothing leads there, but it's the same item
  })

  test('is rather a photo than what was computed from it', () => {
    const photo = image('photo', { dtype: 'uint8', bands: 3 })
    expect(below({ load_images: photo, smooth: image('index', { dtype: 'float32' }) })).toBe('photo')
    expect(below({ load_images: image('grey', { dtype: 'uint8' }), smooth: image('index') })).toBe('index')
  })
})

describe('order on the canvas', () => {
  /** The template without any places, as somebody would write it by hand. */
  const bare: Workflow = {
    ...template,
    nodes: Object.fromEntries(Object.entries(template.nodes ?? {}).map(([id, { ui: _, ...use }]) => [id, use])),
    groups: [],
    notes: [],
  }
  const boxes = (graph: ReturnType<typeof toGraph>) =>
    graph.nodes.filter(isStep).map((node) => ({ id: node.id, ...node.position, right: node.position.x + 264 }))

  test('a workflow without places opens in columns, and data goes to the right', () => {
    const graph = toGraph(bare)
    const places = new Map(boxes(graph).map((box) => [box.id, box]))
    for (const { source, target } of graph.wires) {
      expect(places.get(source)!.right, `${source} before ${target}`).toBeLessThan(places.get(target)!.x)
    }
    expect(new Set(boxes(graph).map(({ x, y }) => `${x},${y}`)).size).toBe(graph.nodes.length)
    // The main steps are in one row, and what only the last steps need stands close to them.
    const row = ['images', 'threshold', 'clean', 'split', 'measure', 'summary'].map((id) => places.get(id)!)
    expect(row.map(({ x, y }) => [x, y])).toEqual(row.map((_, index) => [index * 320, 0]))
    expect(['truth', 'measure_truth', 'compare'].map((id) => places.get(id)!.x)).toEqual([960, 1280, 1600])
  })

  test('places in the file stay as they are', () => {
    const [first] = Object.keys(bare.nodes ?? {})
    const nodes = { ...bare.nodes, [first!]: { ...bare.nodes![first!]!, ui: { x: 5, y: 7 } } }
    expect(new Set(boxes(toGraph({ ...bare, nodes })).map(({ x }) => x))).toEqual(new Set([0, 5]))
  })

  test('only the chosen nodes move, their corner stays, and a frame follows', () => {
    const graph = {
      ...CHAIN,
      nodes: CHAIN.nodes.map((node, index) => ({ ...node, position: { x: 900 - 300 * index, y: 100 + 7 * index } })),
    }
    const ids = ['threshold', 'measure_objects']
    const framed = add(graph, [newFrame(graph, 'Both', ids, { x: 0, y: 0 })])
    const after = tidy(framed, ids)
    const at = (id: string) => after.nodes.find((node) => node.id === id)!.position
    expect([at('threshold'), at('measure_objects')]).toEqual([
      { x: 300, y: 107 },
      { x: 620, y: 107 },
    ])
    expect(at('load_images')).toEqual({ x: 900, y: 100 })
    expect(after.nodes.find(isFrame)).toMatchObject({ position: { x: 276, y: 39 }, width: 320 + 264 + 48 })
    expect(
      tidy(framed, ['threshold'])
        .nodes.filter(isStep)
        .map((node) => node.position.x),
    ).toEqual([300, 620, 940])
  })

  test('a loop in a file from somebody else has an end', () => {
    const loop = [
      ...(bare.wires ?? []),
      { from: ['measure', 'objects'], to: ['threshold', 'image'] },
    ] as Workflow['wires']
    expect(boxes(toGraph({ ...bare, wires: loop }))).toHaveLength(Object.keys(bare.nodes ?? {}).length)
  })
})

describe('the clipboard', () => {
  test('holds a workflow, and pasting gives new names', () => {
    const text = toText(CHAIN, ['threshold', 'measure_objects'])
    const flow = fromText(text)
    expect(Object.keys(flow?.nodes ?? {})).toEqual(['threshold', 'measure_objects'])
    const graph = paste(CHAIN, flow!, { x: 100, y: 200 })
    expect(graph.nodes.map((node) => node.id).slice(3)).toEqual(['threshold_2', 'measure_objects_2'])
    expect(stepOf(graph, 'threshold_2')?.position).toEqual({ x: 100, y: 200 })
    expect(graph.wires.slice(3).map((each) => each.id)).toEqual(['threshold_2.labels→measure_objects_2.labels'])
    expect(selectedIds(graph)).toEqual(['threshold_2', 'measure_objects_2'])
  })

  test('keeps the wires from other nodes if asked to', () => {
    const graph = paste(CHAIN, fromText(toText(CHAIN, ['threshold']))!, { x: 0, y: 0 }, true)
    expect(graph.wires.at(-1)?.id).toBe('load_images.image→threshold_2.image')
    expect(paste(EMPTY, fromText(toText(CHAIN, ['threshold']))!, { x: 0, y: 0 }, true).wires).toEqual([])
  })

  test('refuses other text', () => {
    for (const text of ['', 'hello', '{', '[]', '{"a": 1}', 'null', '{"nodoscope": 1, "nodes": {"a": 3}}']) {
      expect(fromText(text)).toBeNull()
    }
  })
})

describe('signatures', () => {
  const of = (graph: Graph) => signatures(CATALOG, graph)

  test('change for a node and all that come after it', () => {
    const [old, now] = [of(CHAIN), of(setParam(CHAIN, 'threshold', INFOS.threshold, 'adjust', 0.5))]
    expect(now.load_images).toBe(old.load_images)
    expect(now.threshold).not.toBe(old.threshold)
    expect(now.measure_objects).not.toBe(old.measure_objects)
  })

  test("don't depend on order, titles or looks", () => {
    const turned = { ...CHAIN, wires: CHAIN.wires.toReversed(), nodes: CHAIN.nodes.toReversed() }
    expect(of(turned)).toEqual(of(CHAIN))
    expect(of(setText({ ...CHAIN, name: 'x' }, 'threshold', 'x'))).toEqual(of(CHAIN))
    const params = (value: object) => of(changeSteps(CHAIN, ['threshold'], () => ({ params: value })))
    expect(params({ adjust: 1, limit: 2 })).toEqual(params({ limit: 2, adjust: 1 }))
  })

  test('of a report depend on the names in it, and on the order of its tables', () => {
    const graph = graphOf(
      ['load', 'threshold', 'measure', 'smooth', 'report'],
      [
        ['load_images.image', 'threshold.image'],
        ['threshold.labels', 'measure_objects.labels'],
        ['load_images.image', 'smooth.image'],
        ['measure_objects.objects', 'report.tables'],
        ['threshold.labels', 'report.tables'],
      ],
    )
    const changed = (other: Graph) => Object.keys(of(graph)).filter((id) => of(graph)[id] !== of(other)[id])
    expect(changed({ ...graph, name: 'Nuclei' })).toEqual(['report'])
    expect(changed(setText(graph, 'threshold', 'Find nuclei'))).toEqual(['report'])
    expect(changed(setText(graph, 'smooth', 'Not in the report'))).toEqual([])
    expect(changed({ ...graph, wires: graph.wires.toReversed() })).toEqual(['report'])
  })

  test('survive a circle', () => {
    const half = connect(CATALOG, graphOf(['smooth', 'smooth']), port('smooth.image'), port('smooth_2.image'))
    const circle = connect(CATALOG, half, port('smooth_2.image'), port('smooth.image'))
    expect(Object.keys(of(circle))).toHaveLength(2)
  })
})

describe('a place for a new node', () => {
  const nodes = graphOf(['load', 'threshold', 'measure']).nodes // side by side, 320 pixels from one to the next

  test('one that covers no other node', () => {
    expect(inTheWay(nodes, { x: 0, y: -200 })?.id).toBe('load_images')
    expect(inTheWay(nodes, { x: 0, y: -400 })).toBeUndefined()
    expect(inTheWay(nodes, { x: 100, y: 150 })?.id).toBe('load_images')
    expect(inTheWay(nodes, { x: 1000, y: 0 })).toBeUndefined()
  })

  test('to the right of the node that it uses, and below everything that is there', () => {
    const [load, threshold, measure] = nodes as [FlowNode, FlowNode, FlowNode]
    expect(behind(measure, nodes, 50)).toEqual({ x: 640 + STEP_WIDTH + 50, y: 0 })
    const { x, y } = behind(load, nodes, 50)
    expect(x).toBe(STEP_WIDTH + 50)
    expect(y).toBeGreaterThanOrEqual(200)
    const lower = { ...threshold, id: 'lower', position: { x, y: y + 100 } }
    expect(behind(load, [...nodes, lower], 50).y).toBeGreaterThan(lower.position.y)
  })
})

describe('search', () => {
  const names = (query: string) => search(CATALOG.nodes, query).map((info) => info.name)

  test('finds by name first', () => {
    expect(names('thr')[0]).toBe('Threshold')
    expect(names('objects').slice(0, 2)).toEqual(['Detect objects', 'Measure objects'])
    expect(names('ground truth')).toEqual(['Compare with ground truth'])
  })

  test('finds a method, a setting, a type and a typo', () => {
    expect(names('otsu')).toEqual(['Threshold'])
    expect(names('labels')).toEqual(['Threshold', 'Measure objects'])
    expect(names('thrshold')).toEqual(['Threshold'])
    expect(names('ÍMAGES')[0]).toBe('Load images')
  })

  test('shows everything without a query, and nothing for nonsense', () => {
    expect(names('')).toHaveLength(CATALOG.nodes.length)
    expect(names('xyzzy')).toEqual([])
    expect(names('a.*(')).toEqual([])
  })
})
