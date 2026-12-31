// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type { Workflow } from '../api/contracts.gen'
import { setFlow } from '../canvas/view'
import { toCatalog } from '../graph/catalog'
import { toWorkflow } from '../graph/convert'
import { setParam } from '../graph/edit'
import { inTheWay } from '../graph/places'
import { CATALOG, CHAIN, graphOf, INFOS, param } from '../graph/testing'
import { EMPTY, isStep, STEP_WIDTH } from '../graph/types'
import { dropped, filesIn, openOwnVersion, openTemplate } from './files'
import { useFlow } from './flow'
import { useLibrary } from './library'
import { dismiss, openDialog, useScreen } from './screen'
import { useStatus } from './status'
import { useWizard } from './wizard'

// The server is a function here. It knows which files carry a workflow, and where it put the others.

const file = (name: string) =>
  new File([carries.includes(name) ? 'made by nodoscope, customXml/item1.xml' : 'content'], name)
const regions = {
  ...INFOS.load,
  id: 'core.load_regions',
  version: '2.0.0',
  inputs: [...INFOS.smooth.inputs, ...INFOS.load.inputs.map((port) => ({ ...port, name: 'file' }))],
  outputs: INFOS.load.outputs.map((port) => ({ ...port, name: 'regions', type: 'Regions' as const })),
}
const drawing = {
  ...INFOS.smooth,
  id: 'core.draw_regions',
  outputs: regions.outputs,
  params: [param('areas', { kind: 'areas', of: 'image' })],
}
const tables = {
  ...INFOS.load,
  id: 'core.load_table',
  outputs: INFOS.load.outputs.map((port) => ({ ...port, type: 'Table' as const })),
}
const marks = { ...regions, id: 'core.load_objects' }
let carries: string[]
let asked: string[]
let uploads: string[][]
let kept: (string | null)[]
let looked: string[]
/** The nodes of each run, and whether it is a quiet one */
let runs: [string[], boolean][]

const run = {
  ...{ id: '1', name: '', state: 'done', created: '', seconds: 1, only: null, saved: null, message: '', quiet: true },
}

function answer(url: string, body?: unknown) {
  const [path = '', query] = url.split('?')
  if (path === '/api/runs') {
    const { workflow, quiet } = JSON.parse(String(body))
    runs.push([Object.keys(workflow.nodes), quiet])
    return Response.json(run)
  }
  if (path.startsWith('/api/runs/')) return Response.json({ info: run, nodes: [], n: 0 })
  if (path.startsWith('/api/templates/')) {
    const own = new URLSearchParams(query).get('own') === 'true'
    const empty = graphOf(['load', 'threshold'], [['load_images.image', 'threshold.image']])
    const graph = own ? empty : setParam(empty, 'load_images', INFOS.load, 'source', 'sample:cells/images')
    const workflow = toWorkflow({ ...graph, name: own ? 'Mine' : 'Sample' })
    return Response.json({ workflow, path: null, folder: null })
  }
  if (path === '/api/workflow/read') {
    const name = new URLSearchParams(query).get('name') ?? ''
    asked.push(name)
    if (!carries.includes(name))
      return Response.json({ message: `${name} holds no workflow.`, hint: '', code: 'bad_file' }, { status: 422 })
    return Response.json({ workflow: { ...toWorkflow(CHAIN), name }, path: null, folder: null })
  }
  if (path === '/api/uploads') {
    kept.push(new URLSearchParams(query).get('keep'))
    return Response.json({ id: String(uploads.push([]) - 1), folder: '' })
  }
  if (path === '/api/files/first') {
    const file = new URLSearchParams(query).get('of') ?? ''
    return Response.json({ name: file.split('/').at(-1), path: file, bytes: 1, changed: 1 })
  }
  if (path === '/api/model/look') {
    looked.push(JSON.parse(String(body)).path)
    return Response.json({ message: 'This is no network.', hint: '', code: 'bad_file' }, { status: 422 })
  }
  const [, upload, name = ''] = path.match(/^\/api\/uploads\/(\d+)\/(.*)$/) ?? []
  uploads[Number(upload)]?.push(decodeURIComponent(name))
  return Response.json(`/uploads/${upload}/${decodeURIComponent(name)}`)
}

const nodes = () =>
  useFlow
    .getState()
    .graph.nodes.filter(isStep)
    .map(({ data }) => [data.type, Object.values(data.params)[0]])

beforeEach(() => {
  ;[carries, asked, uploads, kept, looked, runs] = [[], [], [], [], [], []]
  vi.stubGlobal('fetch', (url: string, { body }: { body?: unknown } = {}) => Promise.resolve(answer(url, body)))
  useLibrary.setState({
    catalog: toCatalog({ ...CATALOG, nodes: [...CATALOG.nodes, regions, drawing, tables, marks] }),
    ready: true,
  })
  useScreen.setState(useScreen.getInitialState(), true)
  useStatus.setState(useStatus.getInitialState(), true)
  useFlow.getState().open({ workflow: toWorkflow(EMPTY), path: null, folder: null })
})

describe('dropped files', () => {
  test.each([
    ...['report.html', 'report.pdf', 'chart.png', 'map.tif', 'photo.JPG', 'trees.gpkg', 'counts.nodoscope.json'],
    'Counts.XLSX',
  ])('a result that carries its workflow opens it: %s', async (name) => {
    carries = [name]
    await dropped([file(name)])
    expect(useFlow.getState().graph.name).toBe(name)
    expect(uploads).toEqual([])
  })

  test('an Excel table is something to work with if there is a workflow already. The other one is only offered', async () => {
    carries = ['counts.xlsx']
    useFlow.getState().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
    const before = nodes()
    await dropped([file('counts.xlsx')])
    expect(nodes()).toEqual([...before, ['core.load_table', '/uploads/0/counts.xlsx']])
    const [message] = useScreen.getState().messages
    expect(message?.text).toBe('counts.xlsx is a table to work with now. It also holds the workflow that made it.')
    expect(message?.action?.label).toBe('Open the workflow')
    message?.action?.run()
    expect(useFlow.getState().graph.name).toBe('counts.xlsx')
    expect(asked).toEqual(['counts.xlsx'])
  })

  test('an Excel table from elsewhere is only sent once', async () => {
    await dropped([file('counts.xlsx')])
    await dropped([file('counts.xlsx')])
    expect(asked).toEqual([])
    expect(nodes().map(([type]) => type)).toEqual(['core.load_table', 'core.load_table'])
    // Other programs put something of their own into the same place.
    await dropped([new File(['customXml/item1.xml'], 'plan.xlsx')])
    expect(asked).toEqual(['plan.xlsx'])
    expect(nodes()).toHaveLength(3)
    expect(useScreen.getState().messages).toEqual([])
  })

  test('a large photo is only sent once, because one can see that it holds no workflow', async () => {
    await dropped([file('photo.tif')])
    expect(asked).toEqual([])
    expect(uploads).toEqual([['photo.tif']])
    await dropped([file('plots.geojson')])
    expect(asked).toEqual(['plots.geojson'])
  })

  test('images become one node, tables another one, and each file with plots its own', async () => {
    const names = ['b.tif', 'plots.shp', 'plots.dbf', 'a.jpg', 'plots.shx', 'b.tfw', 'c.kml', 'notes.txt']
    await dropped([...names, 'may.csv', 'June.XLSX'].map(file))
    expect(nodes()).toEqual([
      ['core.load_images', ['/uploads/0/b.tif', '/uploads/0/a.jpg']],
      ['core.load_regions', '/uploads/1/plots.shp'],
      ['core.load_regions', '/uploads/2/c.kml'],
      ['core.load_table', ['/uploads/3/may.csv', '/uploads/3/June.XLSX']],
    ])
    // What belongs to a file goes to the same place, because it can't be read without it.
    expect(uploads.map((names) => names.toSorted())).toEqual([
      ['a.jpg', 'b.tfw', 'b.tif'],
      ['plots.dbf', 'plots.shp', 'plots.shx'],
      ['c.kml'],
      ['June.XLSX', 'may.csv'],
    ])
  })

  test.each([
    ['photo.png', 'core.load_images'],
    ['plots.gpkg', 'core.load_regions'],
    ['counts.csv', 'core.load_table'],
  ])('%s without a workflow is something to work with', async (name, type) => {
    await dropped([file(name)])
    expect(nodes()).toEqual([[type, `/uploads/0/${name}`]])
    expect(useScreen.getState().messages).toEqual([])
  })

  test.each([
    ['coco.json', '{"info": {}, "images": []}'],
    ['a.xml', '<annotation><filename>'],
    ['a.txt', '0 0.5 0.5 0.1 0.25\n'],
  ])('%s says what is on the images, so it becomes a node that gets them', async (name, content) => {
    await dropped([file('a.png'), new File([content], name), file('map.tif.aux.xml')])
    expect(nodes()).toEqual([
      ['core.load_images', '/uploads/0/a.png'],
      ['core.load_objects', `/uploads/1/${name}`],
    ])
    const [wire] = useFlow.getState().graph.wires
    expect(wire).toMatchObject({ source: 'load_images', target: 'load_objects', targetHandle: 'image' })
  })

  test('if one file has boxes, the others of its kind belong to it: an empty one, and the names of the classes', async () => {
    const names = ['classes.txt', 'b.txt', 'a.txt', 'c.docx']
    await dropped(names.map((name) => new File([name === 'a.txt' ? '1 0.5 0.5 0.1 0.25' : ''], name)))
    expect(nodes()).toEqual([['core.load_objects', ['/uploads/0/classes.txt', '/uploads/0/b.txt', '/uploads/0/a.txt']]])
  })

  describe('plots, if the workflow waits for somebody to draw them,', () => {
    const wires: Workflow['wires'] = [
      { from: ['images', 'image'], to: ['plots', 'image'] },
      { from: ['plots', 'regions'], to: ['points', 'regions'] },
    ]
    /** A workflow with a node to draw plots in, and with `more` in it. */
    const open = (more: object = {}, others: object = {}) => {
      const use = { version: '1.0.0', params: {} }
      const nodes = {
        images: { ...use, type: 'core.load_images' },
        plots: { ...use, type: 'core.draw_regions', title: 'Plots', ...more },
        points: { ...use, type: 'core.count_by_hand' },
        ...others,
      }
      const workflow: Workflow = { ...toWorkflow(EMPTY), nodes, wires }
      useFlow.getState().open({ workflow, path: null, folder: null })
    }
    const now = () => toWorkflow(useFlow.getState().graph)
    const kinds = () => nodes().map(([type]) => type)

    test('come from the file. Name, place and wires of the node stay', async () => {
      open()
      const before = now()
      useScreen.setState({ watched: 'plots', drawing: true })
      await dropped([file('trial.gpkg')])
      const use = { type: 'core.load_regions', version: '2.0.0', params: { file: '/uploads/0/trial.gpkg' } }
      expect(now()).toEqual({ ...before, nodes: { ...before.nodes, plots: { ...before.nodes?.plots, ...use } } })
      expect(useScreen.getState()).toMatchObject({ watched: 'plots', drawing: false })
      const said = useScreen.getState().messages.map(({ text }) => text)
      expect(said).toEqual(['The regions come from trial.gpkg now, so nobody has to draw them.'])
      useFlow.getState().undo()
      expect(now()).toEqual(before)
    })

    test('get a node of their own if there is a second file', async () => {
      open()
      await dropped([file('north.kml'), file('south.kml')])
      expect(kinds()).toEqual(['core.load_images', 'core.load_regions', 'core.count_by_hand', 'core.load_regions'])
    })

    test.each([
      ['something is drawn there', { params: { areas: [{ image: 'a', areas: [{ corners: [] }] }] } }],
      ['the node is switched off', { mode: 'mute' }],
    ])('get a node of their own if %s', async (_, more) => {
      open(more)
      await dropped([file('trial.gpkg')])
      expect(kinds().slice(1)).toEqual(['core.draw_regions', 'core.count_by_hand', 'core.load_regions'])
      expect(useScreen.getState().messages).toEqual([])
    })

    test('go to a node that waits for such a file, if there is one', async () => {
      open({}, { more: { type: 'core.load_regions', version: '2.0.0', params: {} } })
      await dropped([file('trial.gpkg')])
      expect(nodes().slice(1)).toEqual([
        ['core.draw_regions', undefined],
        ['core.count_by_hand', undefined],
        ['core.load_regions', '/uploads/0/trial.gpkg'],
      ])
    })

    test('can be chosen on the node as well. Until there is a file, it stays as it is', async () => {
      open()
      openDialog({ name: 'files', node: 'plots', port: 'file', type: 'core.load_regions' })
      expect(kinds()[1]).toBe('core.draw_regions')
      await dropped([file('trial.png')]) // the only kind that a file can have in this library
      expect(nodes()[1]).toEqual(['core.load_regions', '/uploads/0/trial.png'])
      expect(nodes()).toHaveLength(3)
      expect(useScreen.getState()).toMatchObject({ dialog: null, messages: [] })
    })
  })

  describe('on the canvas', () => {
    const steps = () => useFlow.getState().graph.nodes.filter(isStep)
    const at = { x: 500, y: 300 }

    // A point of the window is the same point of the canvas here.
    beforeEach(() => setFlow({ screenToFlowPosition: (at: object) => at, getInternalNode: () => undefined } as never))
    afterEach(() => setFlow(null))

    test('new nodes appear at the pointer, and none of them covers another one', async () => {
      const marks = new File(['{"images": []}'], 'coco.json')
      await dropped([...['a.png', 'plots.gpkg', 'may.csv', 'b.kml'].map(file), marks], at)
      const [images, plots, , , objects] = steps()
      expect(images?.position).toEqual({ x: 460, y: 284 })
      expect(steps()).toHaveLength(5)
      for (const node of steps()) {
        const others = steps().filter(({ id }) => id !== node.id)
        expect(inTheWay(others, node.position), node.id).toBeUndefined()
      }
      // The first one that gets the images is in the same row, and the others are below it.
      expect(plots?.data.type).toBe('core.load_regions')
      expect(plots?.position.y).toBe(284)
      expect(plots?.position.x).toBeGreaterThan(460 + STEP_WIDTH)
      expect(objects?.data.type).toBe('core.load_objects')
      expect(objects?.position.x).toBe(plots?.position.x)
    })

    test('a node that takes such files gets them if they are dropped on it. Any other place makes a new one', async () => {
      await dropped([file('a.png')], at)
      await dropped([file('b.png'), file('c.png')], { x: at.x + 100, y: at.y + 200 })
      expect(nodes()).toEqual([['core.load_images', ['/uploads/1/b.png', '/uploads/1/c.png']]])
      useFlow.getState().undo()
      expect(nodes()).toEqual([['core.load_images', '/uploads/0/a.png']])
      await dropped([file('may.csv')], at)
      await dropped([file('d.png')], { x: at.x + 1000, y: at.y })
      await dropped([file('e.png')])
      expect(nodes().map(([type]) => type)).toEqual([
        ...['core.load_images', 'core.load_table', 'core.load_images', 'core.load_images'],
      ])
      expect(nodes()[0]?.[1]).toBe('/uploads/0/a.png')
    })
  })

  describe('networks', () => {
    const { getState: wizard } = useWizard
    const lookedAt = (path: string) => expect.poll(() => looked.at(-1)).toBe(path)

    test('one of them opens the wizard, with the images that came along', async () => {
      await dropped(['best.onnx', 'a.png', 'best.onnx.data', 'b.png'].map(file), { x: 5, y: 6 })
      expect(useScreen.getState().dialog).toEqual({ name: 'wizard' })
      expect(nodes()).toEqual([['core.load_images', ['/uploads/0/a.png', '/uploads/0/b.png']]])
      expect(wizard()).toMatchObject({ to: null, at: { x: 5, y: 6 }, from: { node: 'load_images', port: 'image' } })
      await expect.poll(() => wizard().picture).toEqual({ name: 'a.png', file: '/uploads/0/a.png' })
      await lookedAt('/uploads/1/best.onnx')
      // Its numbers can be in a second file. These are only for now, because the model gets a place of its own.
      expect(uploads[1]?.toSorted()).toEqual(['best.onnx', 'best.onnx.data'])
      expect(kept).toEqual(['true', 'false'])
      await expect.poll(() => wizard().trouble?.message).toBe('This is no network.')
    })

    test('one of PyTorch goes there too, because the program says how to change it', async () => {
      await dropped([file('best.pt')])
      await lookedAt('/uploads/0/best.pt')
      expect(useScreen.getState().dialog).toEqual({ name: 'wizard' })
    })

    test('the node gets it for which the user is choosing one', async () => {
      useFlow.getState().open({ workflow: toWorkflow(graphOf(['detect'])), path: null, folder: null })
      openDialog({ name: 'models', node: 'detect_objects', port: 'model' })
      await dropped([file('best.onnx')])
      expect(wizard().to).toEqual({ node: 'detect_objects', port: 'model' })
      await lookedAt('/uploads/0/best.onnx')
    })

    test('dropped on a node that uses one, it is for this node', async () => {
      useFlow.getState().open({ workflow: toWorkflow(graphOf(['load', 'detect'])), path: null, folder: null })
      setFlow({ screenToFlowPosition: (at: object) => at, getInternalNode: () => undefined } as never)
      await dropped([file('best.onnx')], { x: 330, y: 40 })
      expect(wizard().to).toEqual({ node: 'detect_objects', port: 'model' })
      await dropped([file('best.onnx')], { x: 10, y: 40 })
      openDialog(null)
      await dropped([file('best.onnx')], { x: 10, y: 40 })
      expect(wizard()).toMatchObject({ to: null, at: { x: 10, y: 40 } })
      setFlow(null)
    })

    test('while the wizard is open, it gets the file and the image. The workflow stays as it is', async () => {
      openDialog({ name: 'wizard' })
      await dropped(['map.tif', 'map.tfw', 'best.onnx', 'plots.csv'].map(file))
      await lookedAt('/uploads/0/best.onnx')
      await expect.poll(() => wizard().picture).toEqual({ name: 'map.tif', file: '/uploads/1/map.tif' })
      expect(uploads.map((names) => names.toSorted())).toEqual([['best.onnx'], ['map.tfw', 'map.tif']])
      expect(kept).toEqual(['false', 'false'])
      expect(nodes()).toEqual([])
      await dropped([file('plots.csv')])
      expect(useScreen.getState().messages.at(-1)?.text).toBe("These files can't be used here.")
    })
  })

  test('anything else is refused with a reason', async () => {
    await dropped([file('counts.json')])
    expect(useScreen.getState().messages[0]?.text).toBe('counts.json holds no workflow.')
    await dropped([file('a.docx'), file('b.docx')])
    expect(useScreen.getState().messages.at(-1)?.text).toBe("These files can't be used here.")
    expect(nodes()).toEqual([])
  })

  test('for files that only other programs read, the reason is what to do with them', async () => {
    await dropped([file('a.czi'), file('B.CZI')])
    const [message] = useScreen.getState().messages
    expect(message?.text).toBe("These files can't be used here.")
    expect(message?.hint).toMatch(/^Files that only the program of a microscope reads \(\.czi, \.czi\) .*TIFF/)
  })

  test('nothing is left out without a word', async () => {
    await dropped(['a.jpg', 'b.heic', 'c.HEIC', 'a.jpg.aux.xml'].map(file))
    expect(nodes()).toEqual([['core.load_images', '/uploads/0/a.jpg']])
    const [message] = useScreen.getState().messages
    expect(message?.text).toBe("2 files were left out, because they can't be used here.")
    expect(message?.hint).toContain('Save them as JPEG or PNG first.')
  })

  test('the images can be seen at once, without a word about it', async () => {
    await dropped([file('a.png'), new File(['{"images": []}'], 'coco.json')])
    expect(runs).toEqual([[['load_images'], true]]) // the marks need the image, so they have to wait
    expect(useScreen.getState().messages).toEqual([])
  })

  test('whoever drops many files hears that they are being copied, until they are there', async () => {
    vi.useFakeTimers()
    const held: (() => void)[] = []
    vi.stubGlobal('fetch', (url: string, { body }: { body?: unknown } = {}) =>
      /uploads\/\d/.test(url)
        ? new Promise((arrive) => held.push(() => arrive(answer(url, body))))
        : Promise.resolve(answer(url, body)),
    )
    const said = () => useScreen.getState().messages.map(({ text }) => text)
    const wait = async (time: number, files = 0) => {
      for (const arrive of held.splice(0, files)) arrive()
      await vi.advanceTimersByTimeAsync(time)
      return said()
    }
    const names = ['a.tif', 'b.tif', 'c.tif']
    void dropped(names.map(file))
    expect(await wait(500)).toEqual([])
    expect(await wait(200)).toEqual(['Copying 3 files (21 B): 0 done'])
    expect(await wait(9000, 1)).toEqual(['Copying 3 files (21 B): 1 done'])
    dismiss(useScreen.getState().messages[0]?.id ?? 0)
    expect(await wait(0, 1)).toEqual([]) // whoever closes it has read it
    expect(await wait(0, 1)).toEqual([])
    expect(nodes()).toEqual([['core.load_images', names.map((name) => `/uploads/0/${name}`)]])

    void dropped([file('d.tif')])
    expect(await wait(700)).toEqual(['Copying 1 file (7 B)…'])
    expect(await wait(0, 1)).toEqual([])
    vi.useRealTimers()
  })

  test('the first of the new images is the one to look at, but a table changes nothing about that', async () => {
    const watched = () => useStatus.getState().item
    useStatus.setState({ item: 'old' })
    await dropped([file('may.csv')])
    expect(watched()).toBe('old')
    await dropped([file('a.png')])
    expect(watched()).toBeNull()
  })

  test('nobody has to wait for a quick look while another run is working', async () => {
    useStatus.setState({ runs: [{ ...run, state: 'running', quiet: false }] })
    await dropped([file('a.png')])
    expect(runs).toEqual([])
  })
})

describe('a folder that is dropped', () => {
  const entry = (name: string, inside?: object[]) => ({
    name,
    isFile: !inside,
    isDirectory: !!inside,
    file: (done: (found: File) => void) => done(file(name)),
    // The browser gives a hundred at most, and has nothing left at the end.
    createReader: () => ({ readEntries: (done: (some: object[]) => void) => done(inside?.splice(0, 2) ?? []) }),
  })
  const item = (found: ReturnType<typeof entry> | null, name = found?.name ?? '') => ({
    kind: 'file',
    webkitGetAsEntry: () => found,
    getAsFile: () => file(name),
  })
  const names = async (...items: object[]) =>
    (await filesIn({ items } as unknown as DataTransfer)).map((found) => found.name)

  test('stands for the files in it, in the order that people expect', async () => {
    const deeper = entry('old', [entry('x.tif')])
    const folder = entry(
      'photos',
      ['b10.tif', '.DS_Store', 'b2.tif', 'a.tif'].map((name) => entry(name)).concat(deeper),
    )
    expect(await names(item(folder), item(entry('plots.gpkg')))).toEqual(['a.tif', 'b2.tif', 'b10.tif', 'plots.gpkg'])
  })

  test('what is no file has nothing in it, and a file without an entry is still a file', async () => {
    expect(await names(item(null, 'a.tif'), { kind: 'string', webkitGetAsEntry: () => null })).toEqual(['a.tif'])
  })
})

describe('files for the node that the user is choosing some for', () => {
  beforeEach(() => {
    useFlow.getState().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
    openDialog({ name: 'files', node: 'load_images', port: 'source' })
  })

  test('go there, and the dialog has done its work', async () => {
    await dropped([file('b.png'), file('a.png'), file('notes.txt')])
    expect(nodes()[0]).toEqual(['core.load_images', ['/uploads/0/b.png', '/uploads/0/a.png']])
    expect(nodes()).toHaveLength(3)
    expect(useScreen.getState().dialog).toBeNull()
    expect(runs).toEqual([[['load_images'], true]])
  })

  test('if they are of another kind, the dialog stays and says which ones are possible', async () => {
    const hint = () => useScreen.getState().messages.at(-1)?.hint
    await dropped([file('a.czi')])
    expect(hint()).toContain('Save the images as TIFF')
    await dropped([file('a.txt')])
    expect(hint()).toBe('Possible are .png')
    expect(useScreen.getState().dialog?.name).toBe('files')
    expect(uploads).toEqual([])
  })
})

describe('templates', () => {
  const source = () => nodes()[0]?.[1]

  test('one with samples is ready to run', async () => {
    await openTemplate('cells')
    expect(source()).toBe('sample:cells/images')
    expect(useFlow.getState().template).toBe('cells')
    expect(useScreen.getState()).toMatchObject({ dialog: null, panel: null })
  })

  test('one for own images asks for them and says what to do', async () => {
    await openTemplate('cells', true)
    expect(source()).toBeUndefined()
    expect(useFlow.getState().template).toBeNull()
    expect(useScreen.getState()).toMatchObject({
      dialog: { name: 'files', node: 'load_images', port: 'source' },
      panel: 'guide',
    })
  })

  test('images that were put into the one with samples move to the other one', async () => {
    await openTemplate('cells')
    await dropped([file('mine.png')], undefined)
    expect(nodes()).toHaveLength(3) // nothing waited for images, so they got a node of their own
    useFlow.getState().undo()
    openDialog({ name: 'files', node: 'load_images', port: 'source' })
    await dropped([file('mine.png')])
    await openOwnVersion()
    expect(useFlow.getState().graph.name).toBe('Mine')
    expect(source()).toBe('/uploads/1/mine.png')
    expect(useScreen.getState()).toMatchObject({ dialog: null, panel: 'guide' })
    expect(useScreen.getState().messages.at(-1)?.action?.label).toBe('Bring it back') // the other one
  })
})
