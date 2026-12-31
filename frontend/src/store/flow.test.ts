import { EdgeChangeset, NodeChangeset } from '@xyflow/react'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import type { OpenedWorkflow } from '../api/contracts.gen'
import { toWorkflow } from '../graph/convert'
import { add, newFrame, setParam } from '../graph/edit'
import { CHAIN, INFOS } from '../graph/testing'
import { type FlowNode, stepOf } from '../graph/types'
import { asText, useFlow } from './flow'

const flow = () => useFlow.getState()
const adjust = () => stepOf(flow().graph, 'threshold')?.data.params.adjust
const placeOf = (id: string) => flow().graph.nodes.find((node) => node.id === id)?.position

function setAdjust(value: number) {
  flow().edit((graph) => setParam(graph, 'threshold', INFOS.threshold, 'adjust', value), 'threshold.adjust')
}

function drag(id: string, x: number, y: number, dragging: boolean) {
  flow().applyNodes(new NodeChangeset<FlowNode>([{ type: 'position', id, position: { x, y }, dragging }]))
}

beforeEach(() => {
  vi.useFakeTimers()
  flow().open({ workflow: toWorkflow(CHAIN), path: null, folder: null })
})

describe('undo and redo', () => {
  test('go back and forth', () => {
    setAdjust(0.5)
    vi.advanceTimersByTime(5000)
    setAdjust(0.7)
    flow().undo()
    expect(adjust()).toBe(0.5)
    flow().undo()
    expect(adjust()).toBeUndefined()
    flow().undo() // nothing left
    flow().redo()
    flow().redo()
    expect(adjust()).toBe(0.7)
  })

  test('a new change ends the way forward', () => {
    setAdjust(0.5)
    flow().undo()
    flow().edit((graph) => ({ ...graph, name: 'Other' }))
    expect(flow().future).toEqual([])
  })

  test('moving a slider is one step', () => {
    for (const value of [0.9, 0.8, 0.7]) {
      setAdjust(value)
      vi.advanceTimersByTime(100)
    }
    expect(flow().past).toHaveLength(1)
    flow().undo()
    setAdjust(0.6) // right after an undo, this is a step of its own
    expect(flow().past).toHaveLength(1)
    flow().undo()
    expect(adjust()).toBeUndefined()
  })

  test('an edit without effect leaves no step', () => {
    flow().edit((graph) => graph)
    expect(flow().past).toEqual([])
  })
})

describe('moves', () => {
  test('are one step from start to end', () => {
    drag('threshold', 330, 0, true)
    drag('threshold', 400, 50, true)
    expect(flow().past).toHaveLength(0)
    drag('threshold', 400, 50, false)
    expect(flow().past).toHaveLength(1)
    flow().undo()
    expect(placeOf('threshold')).toEqual({ x: 320, y: 0 })
  })

  test('with the arrow keys are joined', () => {
    drag('threshold', 325, 0, false)
    vi.advanceTimersByTime(200)
    drag('threshold', 330, 0, false)
    expect(flow().past).toHaveLength(1)
  })

  test('of a frame take along what is inside when they begin', () => {
    flow().edit((graph) => add(graph, [newFrame(graph, 'Find', ['load_images', 'threshold'], { x: 0, y: 0 })]))
    const start = placeOf('frame:1')!
    drag('frame:1', start.x + 10, start.y, true)
    drag('frame:1', start.x + 1000, start.y + 20, true) // now over the third node, which stays
    drag('frame:1', start.x + 1000, start.y + 20, false)
    expect(placeOf('load_images')).toEqual({ x: 1000, y: 20 })
    expect(placeOf('threshold')).toEqual({ x: 1320, y: 20 })
    expect(placeOf('measure_objects')).toEqual({ x: 640, y: 0 })
    flow().undo()
    expect(placeOf('threshold')).toEqual({ x: 320, y: 0 })
  })

  test('selecting and measuring are no steps', () => {
    const measured = { width: 264, height: 120 }
    flow().applyNodes(
      new NodeChangeset<FlowNode>([
        { type: 'select', id: 'threshold', selected: true },
        { type: 'dimensions', id: 'threshold', dimensions: measured },
      ]),
    )
    flow().applyWires(new EdgeChangeset([{ type: 'select', id: flow().graph.wires[0]!.id, selected: true }]))
    expect(flow().past).toEqual([])
    expect(stepOf(flow().graph, 'threshold')).toMatchObject({ selected: true, measured })
    expect(asText(flow().graph)).toBe(flow().saved) // and there is nothing to save
  })

  test('changing the size is one step', () => {
    const size = (width: number, resizing: boolean) =>
      flow().applyNodes(
        new NodeChangeset<FlowNode>([
          { type: 'dimensions', id: 'threshold', dimensions: { width, height: 100 }, resizing, setAttributes: 'width' },
        ]),
      )
    size(280, true)
    size(300, true)
    size(300, false)
    expect(flow().past).toHaveLength(1)
    expect(toWorkflow(flow().graph).nodes?.threshold?.ui?.width).toBe(300)
  })
})

describe('saving somewhere else', () => {
  const images = () => stepOf(flow().graph, 'load_images')?.data.params.source
  const setImages = (source: string[]) =>
    flow().edit((graph) => setParam(graph, 'load_images', INFOS.load, 'source', source))

  /** What the server answers: paths start at the new folder now. */
  function written(source: string[]): OpenedWorkflow {
    const workflow = toWorkflow(flow().graph)
    workflow.nodes!.load_images!.params = { source }
    return { workflow, path: '/trials/2026/count.nodoscope.json', folder: '/trials/2026' }
  }

  test('writes the paths as the file has them', () => {
    setImages(['photos/a.png'])
    flow().savedAs(written(['../../photos/a.png']), flow().graph)
    expect(images()).toEqual(['../../photos/a.png'])
    expect(flow()).toMatchObject({ path: '/trials/2026/count.nodoscope.json', folder: '/trials/2026' })
    expect(asText(flow().graph)).toBe(flow().saved)
  })

  test('changes the same paths in every step of undo and redo', () => {
    setImages(['photos/a.png'])
    vi.advanceTimersByTime(5000)
    setAdjust(0.5)
    vi.advanceTimersByTime(5000)
    setAdjust(0.7)
    flow().undo()
    flow().savedAs(written(['../../photos/a.png']), flow().graph)
    flow().redo()
    expect([images(), adjust()]).toEqual([['../../photos/a.png'], 0.7])
    flow().undo()
    flow().undo()
    expect([images(), adjust()]).toEqual([['../../photos/a.png'], undefined])
    flow().undo() // from before these images were chosen
    expect(images()).toEqual(stepOf(CHAIN, 'load_images')?.data.params.source)
  })

  test('keeps what the user changes meanwhile, and says that it is not saved', () => {
    setImages(['photos/a.png'])
    const sent = flow().graph
    const answer = written(['../../photos/a.png'])
    setAdjust(0.5)
    setImages(['photos/b.png'])
    flow().savedAs(answer, sent)
    expect([images(), adjust()]).toEqual([['photos/b.png'], 0.5])
    expect(asText(flow().graph)).not.toBe(flow().saved)
  })

  test('takes over what the workflow needs', () => {
    const answer = written([])
    answer.workflow.requires = { packs: { core: '0.1.0' }, models: {} }
    flow().savedAs(answer, flow().graph)
    expect(flow().graph.requires).toEqual({ packs: { core: '0.1.0' }, models: {} })
    expect(asText(flow().graph)).toBe(flow().saved)
  })
})
