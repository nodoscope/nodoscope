import { Deck, type Layer, OrthographicView } from '@deck.gl/core'
import { t } from '../i18n'
import { glide, lookAt, useLooking } from './looking'
import { limits, type View } from './place'
import { useStage } from './stageState'

// The part of the page that deck.gl draws on. It is made once and then moved to where it is needed: a new one would make
// the graphics driver prepare everything again, and browsers allow only a few.

type Stage = { element: HTMLDivElement; deck: Deck<OrthographicView> }

let stage: Stage | null = null

const VIEW = new OrthographicView({ id: 'picture', flipY: true })
const CONTROLLER = { dragRotate: false, touchRotate: false, scrollZoom: { speed: 0.008 }, keyboard: true }
/** While the user draws, a double click is two clicks. The arrow keys belong to Board.tsx then, which takes smaller steps. */
const FOR_DRAWING = { ...CONTROLLER, doubleClickZoom: false, keyboard: { moveSpeed: 0 } }

function stateOf(view: View) {
  const { image, frame } = useLooking.getState()
  const { least, most } = image ? limits(image, frame) : { least: view.zoom, most: view.zoom }
  return { target: [view.x, view.y, 0] as [number, number, number], zoom: view.zoom, minZoom: least, maxZoom: most }
}

type Moved = { target?: number[]; zoom?: number | number[]; transitionDuration?: number | 'auto' }

function make(home: HTMLElement): Stage | null {
  if (!document.createElement('canvas').getContext('webgl2')) {
    useStage.setState({ missing: true })
    return null
  }
  const element = document.createElement('div')
  element.className = 'absolute inset-0'
  home.prepend(element) // deck.gl looks for its size at once
  const deck = new Deck<OrthographicView>({
    parent: element,
    views: VIEW,
    controller: CONTROLLER,
    viewState: stateOf(useLooking.getState().view ?? { x: 0, y: 0, zoom: 0 }),
    getCursor: ({ isDragging }) => (isDragging ? 'grabbing' : 'inherit'),
    onViewStateChange: ({ viewState }) => {
      const { target: [x = 0, y = 0] = [], zoom, transitionDuration } = viewState as Moved
      const view = { x, y, zoom: Number(zoom) }
      // Keys and double clicks move in one large step. That one is shown as a movement.
      if (transitionDuration) glide(view)
      else lookAt(view)
    },
    onDeviceInitialized: ({ info }) => {
      const software = info.gpuType === 'cpu' || /llvmpipe|basic render/i.test(info.renderer)
      useStage.setState({ slow: software })
    },
    onError: (problem) => console.error(problem),
  })
  const canvas = element.querySelector('canvas')
  canvas?.setAttribute('role', 'application') // the arrow keys act on it
  canvas?.setAttribute('aria-label', t('viewer.picture'))
  canvas?.setAttribute('tabindex', '0') // deck.gl does it too, but only when the graphics chip is ready
  useLooking.subscribe(({ view, frame }, old) => {
    if (view && (view !== old.view || frame !== old.frame)) deck.setProps({ viewState: stateOf(view) })
  })
  return { element, deck }
}

/** Puts it into this element, below everything else there. Returns a function that takes it away again. */
export function enter(home: HTMLElement, drawing = false): () => void {
  stage ??= make(home)
  if (!stage) return () => {}
  const { element, deck } = stage
  deck.setProps({ controller: drawing ? FOR_DRAWING : CONTROLLER })
  home.prepend(element)
  return () => element.remove()
}

export const draw = (layers: Layer[]) => stage?.deck.setProps({ layers })
