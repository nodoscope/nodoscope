import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { basename, join, resolve } from 'node:path'
import { test as base, expect, type Locator, type Page } from '@playwright/test'
import type axe from 'axe-core'
import { type Environment, ROOT, Server } from './server'

export { expect }

/**
 * For what appears after a run. The first one loads large libraries. On GitHub's computers this takes up to 20 seconds,
 * and once in a while one of them does nothing at all for a minute or more, whatever our processes are doing.
 */
export const RUN = { timeout: process.env.CI ? 240_000 : 60_000 }

const python = (program: string, folder: string) =>
  execFileSync('uv', ['run', '--no-sync', '--project', ROOT, 'python', join(import.meta.dirname, program), folder], {
    stdio: 'pipe',
  })

/**
 * A small map of a field with the plots A1, A2, B1 and B2, and a workflow for it, which has no places for its nodes. In
 * the one called drawing, nobody has drawn the plots yet.
 */
export function makeField(folder: string, name: 'field' | 'drawing' = 'field'): string {
  python('field.py', folder)
  return join(folder, `${name}.nodoscope.json`)
}
export const FIELD_NODES = 8
export const DRAWING_NODES = 9

/** Photos of somebody's seeds, and a folder with files that Nodoscope can't read. */
export function makeSeeds(folder: string): string[] {
  python('seeds.py', folder)
  return [1, 2, 3, 4].map((number) => join(folder, `seeds/IMG_${number}.JPG`))
}

/** Five photos of a drone. DJI_0001 and DJI_0003 show the same ground as others. */
export function makeFlight(folder: string): string {
  python('flight.py', folder)
  return join(folder, 'flight')
}

/**
 * Photos with a red, a green and a blue rectangle in each, two networks that find them, and two that say of every pixel
 * which of these colours it has. Of each kind, one is part of a workflow and nobody has described the other one.
 */
export function makeNetworks(folder: string) {
  python('network.py', folder)
  const at = (name: string) => join(folder, name)
  return {
    dim: at('dim.onnx'),
    bright: at('bright.onnx'),
    painting: at('painting.onnx'),
    sorting: at('sorting.onnx'),
    shapes: at('shapes.nodoscope.json'),
    pixels: at('pixels.nodoscope.json'),
    photos: [0, 1, 2, 3].map((number) => at(`photos/photo_${number}.png`)),
  }
}
/** The colours of the rectangles in the photos. */
export const [RED, GREEN, BLUE] = [
  [105, 20, 20],
  [20, 105, 20],
  [20, 20, 105],
] as const

type Colour = readonly [number, number, number]

/** How many pixels of this part of the page have this colour, give or take a little. */
export async function pixelsOf(part: Locator, colour: Colour): Promise<number> {
  const picture = (await part.screenshot()).toString('base64')
  return part.page().evaluate(
    async ({ picture, colour }) => {
      const file = new Blob([Uint8Array.from(atob(picture), (letter) => letter.charCodeAt(0))])
      const image = await createImageBitmap(file)
      const pen = new OffscreenCanvas(image.width, image.height).getContext('2d')
      pen?.drawImage(image, 0, 0)
      const { data } = pen?.getImageData(0, 0, image.width, image.height) ?? { data: [] }
      let count = 0
      for (let at = 0; at < data.length; at += 4) {
        if (colour.every((value, place) => Math.abs((data[at + place] ?? 0) - value) <= 4)) count += 1
      }
      return count
    },
    { picture, colour },
  )
}

const PACKAGE = resolve(import.meta.dirname, '../../packages/nodoscope/src/nodoscope')
/** Five images of cell nuclei. */
export const SAMPLE = join(PACKAGE, 'samples/nuclei-5/images')
const CORE: { nodes: { id: string; version: string }[] } = JSON.parse(
  readFileSync(join(PACKAGE, 'core_nodes/nodes.json'), 'utf8'),
)

/** For workflows that a test writes itself. */
export const node = (name: string, x: number, params = {}, y = 0) => {
  const type = `core.${name}`
  return { type, version: CORE.nodes.find(({ id }) => id === type)?.version, params, ui: { x, y } }
}
export const wire = (from: string, to: string) => ({ from: from.split('.'), to: to.split('.') })

/** A menu and a tooltip appear on top of the page and belong to none of its parts. */
const ON_TOP = /role="(menu|tooltip)"/

/** Looks at one screen after the other, and keeps what is wrong with them. Needs `axe.source` on the page first. */
export function inspector(page: Page) {
  const found: string[] = []
  /** Names, roles, headings and the keyboard are the same in both themes. Colours aren't. */
  async function look(screen: string, at = page) {
    for (const colorScheme of ['light', 'dark'] as const) {
      await at.emulateMedia({ colorScheme })
      await at.waitForFunction(() => !document.getAnimations().some((each) => each instanceof CSSTransition))
      const mistakes = await at.evaluate(
        async (only) => {
          const { violations } = await (window as unknown as { axe: typeof axe }).axe.run(document, {
            resultTypes: ['violations'],
            iframes: false, // nothing can run in that of a report
            ...(only && { runOnly: only }),
          })
          return violations.flatMap(({ id, nodes }) =>
            nodes.map(({ html, failureSummary }) => ({ id, html, text: `${failureSummary}\n${html}` })),
          )
        },
        colorScheme === 'dark' ? ['color-contrast'] : null,
      )
      for (const { id, html, text } of mistakes) {
        if (id !== 'region' || !ON_TOP.test(html)) found.push(`${screen}, ${colorScheme}, ${id}: ${text}`)
      }
    }
  }
  return { found, look }
}

/** What the page says while somebody holds files over it. */
const DROP = 'Drop images, plots, tables, a model, a workflow or a result'

/** The editor, as a user sees it. */
export class Editor {
  readonly page: Page
  readonly server: Server
  /** Nodes that do something. Notes and frames aren't among them. */
  readonly steps: Locator
  readonly wires: Locator
  readonly canvas: Locator
  /** What the page may report, because a test makes that mistake on purpose */
  readonly expected: RegExp[] = [...HARMLESS]

  constructor(page: Page, server: Server) {
    this.page = page
    this.server = server
    this.steps = page.locator('.react-flow__node-step')
    this.wires = page.locator('.react-flow__edge')
    this.canvas = page.locator('.react-flow__pane')
  }

  /** With a file, as `nodoscope edit <file>` does it. */
  async open(file?: string) {
    const asked = new URLSearchParams({ key: this.server.key })
    if (file) asked.set('handover', await this.handOver(file))
    await this.page.goto(`/?${asked}`)
  }

  private async handOver(file: string): Promise<string> {
    const headers = { Authorization: `Bearer ${this.server.key}` }
    const found = await this.page.request.get('/api/workflow', { headers, params: { path: file } })
    const data = { opened: await found.json(), unsaved: false }
    return (await this.page.request.post('/api/handovers', { headers, data })).json()
  }

  step = (id: string): Locator => this.page.locator(`.react-flow__node-step[data-id="${id}"]`)
  button = (name: string): Locator => this.page.getByRole('button', { name, exact: true })

  /** Nodes with one of these lights. */
  lit = (...lights: string[]): Locator => this.page.locator(lights.map((light) => `.step[data-light=${light}]`).join())

  async openTemplate(name: string, steps: number) {
    await this.page.getByRole('button', { name: new RegExp(name) }).click()
    await expect(this.steps.filter({ visible: true })).toHaveCount(steps) // until then, no node can have the focus
  }

  /** Until every node of the workflow is green and the page has its results. The light is quicker. */
  async allGreen(steps: number) {
    await expect(this.steps).toHaveCount(steps)
    await expect(this.lit('done', 'cached')).toHaveCount(steps, RUN)
    await expect(this.page.locator('.step[aria-busy=true]')).toHaveCount(0, RUN)
  }

  /**
   * Files from the folders of this computer. On the canvas, they come to its upper left corner, where no node is.
   * `meanwhile` happens before the user lets go of them.
   */
  async drop(target: Locator, paths: string[], meanwhile?: () => Promise<void>) {
    const files = paths.map((path) => [basename(path), readFileSync(path).toString('base64')] as const)
    const dataTransfer = await this.page.evaluateHandle((files) => {
      const data = new DataTransfer()
      for (const [name, text] of files) {
        data.items.add(new File([Uint8Array.from(atob(text), (letter) => letter.charCodeAt(0))], name))
      }
      return data
    }, files)
    const box = target === this.canvas ? null : await target.boundingBox()
    const event = { dataTransfer, ...(box && { clientX: box.x + box.width / 2, clientY: box.y + box.height / 2 }) }
    await target.dispatchEvent('dragover', event)
    await expect(this.page.getByText(DROP, { exact: true })).toBeVisible()
    await meanwhile?.()
    await target.dispatchEvent('drop', event)
    await expect(this.page.getByText(DROP, { exact: true })).toHaveCount(0)
  }

  /** Every run the server knows, also those of other tests. */
  async runs(): Promise<unknown[]> {
    return (await this.page.request.get('/api/runs')).json()
  }

  /** The workflow on the screen: names, places, texts and settings of all nodes, and all wires. Without the results. */
  drawn(): Promise<unknown> {
    return this.page.evaluate(() => {
      const textOf = (node: HTMLElement) => {
        const copy = node.cloneNode(true) as HTMLElement
        for (const preview of copy.querySelectorAll('.preview')) preview.remove()
        return copy.textContent
      }
      const values = (node: HTMLElement) =>
        [...node.querySelectorAll<HTMLInputElement | HTMLSelectElement>('input, select')].map((field) => field.value)
      return {
        nodes: [...document.querySelectorAll<HTMLElement>('.react-flow__node')]
          .map((node) => [node.dataset.id, node.style.transform, textOf(node), ...values(node)])
          .sort(),
        wires: [...document.querySelectorAll<HTMLElement>('.react-flow__edge')].map((wire) => wire.dataset.id).sort(),
      }
    })
  }
}

/** What the browser reports although nothing is wrong. */
export const HARMLESS = [
  /GL Driver Message .*GPU stall due to ReadPixels/, // this browser draws without a graphics chip, which is slow
  /^Blocked script execution in '[^']*\/(api\/artifact\/page\?|page\.html')/, // Playwright's own. A report has none
]

type Last = { file?: string; server?: Server }

/** Every test also fails if the page reports a mistake. */
export const test = base.extend<{ server: Server; editor: Editor }, { environment: Environment; last: Last }>({
  /** For the server. No test uses the Docker of this computer: nobody listens at port 9. */
  environment: [
    { DOCKER_HOST: 'tcp://127.0.0.1:9', NODOSCOPE_NODEODM: 'http://127.0.0.1:9' },
    { scope: 'worker', option: true },
  ],
  last: [
    // biome-ignore lint/correctness/noEmptyPattern: Playwright reads here what this needs, which is nothing
    async ({}, use) => {
      const last: Last = {}
      await use(last)
      await last.server?.stop()
    },
    { scope: 'worker' },
  ],
  /** All tests of a file share one. It starts with an empty cache, so no file depends on what another one ran. */
  server: async ({ last, environment }, use, info) => {
    if (!last.server || last.file !== info.file) {
      await last.server?.stop()
      last.server = await Server.start(`${basename(info.file, '.spec.ts')} ${info.workerIndex}`, environment)
      last.file = info.file
    }
    await use(last.server)
    if (info.status !== info.expectedStatus) {
      await info.attach('what the server wrote', { body: last.server.said, contentType: 'text/plain' })
    }
  },
  baseURL: ({ server }, use) => use(server.address),
  editor: async ({ page, server }, use) => {
    const problems: string[] = []
    page.on('console', (message) => {
      const serious = message.type() === 'error' || message.type() === 'warning'
      if (serious) problems.push(message.text())
    })
    page.on('pageerror', (error) => problems.push(error.message))
    // Dialogs begin here, and not in the pictures of whoever runs the tests.
    await page.addInitScript((folder) => {
      if (window !== window.parent) return // a report has no storage
      for (const purpose of ['images', 'models', 'workflows', 'results'])
        localStorage.setItem(`nodoscope.folder.${purpose}`, folder)
    }, server.work)
    const editor = new Editor(page, server)
    await use(editor)
    expect(problems.filter((text) => !editor.expected.some((each) => each.test(text)))).toEqual([])
  },
})
