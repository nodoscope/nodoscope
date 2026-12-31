import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { createServer } from 'node:http'
import type { AddressInfo } from 'node:net'
import { extname, join, resolve } from 'node:path'
import { setTimeout as pause } from 'node:timers/promises'
import { test } from '@playwright/test'
import axe from 'axe-core'
import { build, runnerImport } from 'vite'
import type { ItemList, ItemResult, NodeChanged, Problem, Pyramid, RowsPage, Workflow } from '../src/api/contracts.gen'
import type { Recording } from '../src/demo/standin'
import type { Look } from '../src/demo/tiles'
import { ROOT, type Server } from './server'
import { Editor, expect, HARMLESS, inspector } from './tools'

// The demo on the web site. scripts/demo.py starts two servers and records a small part of what the real demo has. After
// that nothing is left but files, as on GitHub Pages. This takes a minute, so NODOSCOPE_DEMO can name a folder in which
// `scripts/demo.py --quick` has already done it.

const FRONTEND = resolve(import.meta.dirname, '..')
const FOLDER = process.env.NODOSCOPE_DEMO ?? join(process.env.NODOSCOPE_E2E ?? '', 'demo page')

/** What the real server has said. The names are in scripts/demo.py. */
type Answers = {
  steps: {
    what: 'check' | 'run'
    workflow: Workflow
    only: string[] | null
    /** The steps whose results the page shows at that time */
    after: number[]
    nodes: Partial<NodeChanged>[]
    problems: Problem[]
    items: Record<string, Record<string, ItemResult>>
    lists: Record<string, ItemList>
  }[]
  tables: { id: string; query: Record<string, string>; page: RowsPage }[]
  tiles: { id: string; level: number; look: Look; usual: string; file: string }[]
}

const read = <T>(...path: string[]): T => JSON.parse(readFileSync(join(FOLDER, ...path), 'utf8'))
const recording = () => read<Recording>('recording', 'recording.json')
/** A module of the page, for Node. */
const load = async <T>(name: string) => (await runnerImport<T>(`/src/demo/${name}`, { root: FRONTEND })).module

test.beforeAll(async () => {
  if (process.env.NODOSCOPE_DEMO) return
  test.setTimeout(420_000)
  await build({ root: FRONTEND, mode: 'demo', logLevel: 'warn' })
  const words = ['run', '--no-sync', '--project', ROOT, 'python', join(ROOT, 'scripts', 'demo.py'), FOLDER, '--quick']
  execFileSync('uv', words, { stdio: 'pipe' })
})

test('the stand-in says the same as the real server', async () => {
  const { StandIn } = await load<typeof import('../src/demo/standin')>('standin.ts')
  const { steps } = read<Answers>('answers.json')
  // One for all workflows, as the server was. Two of them load the same map, which is then there already.
  const standIn = new StandIn(
    recording(),
    () => {},
    async () => {},
  )
  let names: string[] = []
  for (const [number, { what, workflow, only, after, nodes, problems, items, lists }] of steps.entries()) {
    if (what === 'check' && !after.length) names = [] // another workflow, which nobody has seen yet
    const step = `step ${number}: ${what} ${workflow.name}`
    let [name, lights]: [string, NodeChanged[]] = ['', []]
    if (what === 'check') {
      const found = standIn.check({ workflow, after: after.map((each) => names[each] ?? '') })
      name = found.results
      lights = found.nodes
      expect.soft(found.problems, step).toEqual(problems)
    } else {
      name = standIn.start({ workflow, only }).id
      while (standIn.run(name).info.state !== 'done') await pause(1)
      lights = standIn.run(name).nodes
    }
    names.push(name)
    const short = lights.map((each) =>
      Object.fromEntries(Object.keys(nodes[0] ?? {}).map((key) => [key, each[key as 'node']])),
    )
    expect.soft(byNode(short), step).toEqual(byNode(nodes))
    for (const [key, made] of Object.entries(items))
      expect.soft(standIn.item(name, key).nodes, `${step}, ${key}`).toEqual(made)
    for (const [node, list] of Object.entries(lists))
      expect.soft(standIn.items(name, node), `${step}, ${node}`).toEqual(list)
  }
})

const byNode = (nodes: Partial<NodeChanged>[]) => Object.fromEntries(nodes.map((each) => [each.node, each]))

test('it sorts tables and changes the brightness as the real server does', async () => {
  const { pageOf } = await load<typeof import('../src/demo/table')>('table.ts')
  const { shades } = await load<typeof import('../src/demo/tiles')>('tiles.ts')
  const { tables, tiles } = read<Answers>('answers.json')
  for (const { id, query, page } of tables)
    expect(
      pageOf(read('recording', 'made', id, 'rows.json'), new URLSearchParams(query)),
      JSON.stringify(query),
    ).toEqual(page)
  for (const { id, level, look, usual, file } of tiles) {
    const now = shades(read<Pyramid>('recording', 'made', id, 'about.json'), look, recording().gamma)
    const [before, real] = [readFileSync(join(FOLDER, usual)), readFileSync(join(FOLDER, file))]
    const wrong =
      before.reduce((sum, shade, at) => sum + Math.abs((now[shade] ?? 0) - (real[at] ?? 0)), 0) / real.length
    expect(wrong, file).toBeLessThan(level ? 4 : 1) // of 256 shades. The smaller copies are photos, which lose a little
  }
})

const KINDS: Record<string, string> = {
  '.css': 'text/css',
  '.html': 'text/html',
  '.js': 'text/javascript',
  '.json': 'application/json',
  '.svg': 'image/svg+xml',
  '.webp': 'image/webp',
}

/** A web site that has only files. The demo isn't at its top. */
async function siteAt(place: string) {
  const site = createServer(({ url = '' }, answer) => {
    const path = decodeURIComponent(new URL(url, 'http://site').pathname)
    const file = join(FOLDER, path.slice(place.length) || 'index.html')
    const found = path.startsWith(place) && existsSync(file)
    answer.writeHead(found ? 200 : 404, { 'Content-Type': KINDS[extname(file)] ?? 'application/octet-stream' })
    answer.end(found ? readFileSync(file) : 'Not found')
  })
  await new Promise<void>((done) => site.listen(0, '127.0.0.1', done))
  return { address: `http://127.0.0.1:${(site.address() as AddressInfo).port}${place}`, close: () => site.close() }
}

test('somebody tries all workflows on a web site that has only files', async ({ page }) => {
  const problems: string[] = []
  page.on('pageerror', (problem) => problems.push(problem.message))
  page.on('console', (message) => {
    const harmless = HARMLESS.some((each) => each.test(message.text()))
    if (['error', 'warning'].includes(message.type()) && !harmless) problems.push(message.text())
  })
  const asked = new Set<string>()
  page.on('request', (request) => asked.add(new URL(request.url()).host))
  const site = await siteAt('/nodoscope/demo/')
  const { found, look } = inspector(page)
  const editor = new Editor(page, {} as Server)
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const guide = page.getByRole('region', { name: 'Guide' })
  const message = page.getByRole('status').or(page.getByRole('alert'))
  const set = async (step: string, name: string, value: string) => {
    const field = editor.step(step).getByRole('textbox', { name })
    await field.fill(value)
    await field.press('Enter')
  }

  await page.goto(site.address)
  await expect(message.first()).toContainText('plays a recording')
  await editor.button('Run').click()
  await editor.allGreen(14)
  await expect(editor.step('measure').getByText('155 objects')).toBeVisible()
  await editor.step('compare').locator('.preview > div').first().click()
  await expect(viewer).toContainText(/matched\s*151/)
  await page.evaluate(axe.source)
  await look('the demo')

  await guide.getByRole('button', { name: 'Threshold' }).click()
  await set('threshold', 'Adjust', '1.1')
  await editor.button('Try on this image').click()
  await expect(viewer).toContainText(/matched\s*146/)
  await expect(viewer).toContainText('only this image')

  // What it can't do
  await set('threshold', 'Adjust', '0.9')
  await editor.button('Run').click()
  await expect(message.filter({ hasText: 'This demo has no recording of these settings.' })).toBeVisible()
  await page.keyboard.press('Control+o')
  const open = page.getByRole('dialog', { name: 'Open a workflow' })
  await expect(open.getByRole('alert')).toContainText("This demo can't do that.")
  await page.keyboard.press('Escape')

  await page.reload()
  await expect(editor.steps).toHaveCount(14)
  await expect(editor.step('threshold').getByRole('textbox', { name: 'Adjust' })).toHaveValue('0.9')

  // Two nodes of the next one wait for somebody who counts by hand
  await page.getByRole('link', { name: 'Count trees on a map' }).click()
  await expect(editor.steps).toHaveCount(17)
  await editor.button('Run').click()
  await expect(message.filter({ hasText: 'Count by hand waits for you.' })).toBeVisible()
  await expect(editor.lit('done', 'cached')).toHaveCount(15)
  await editor.step('count').locator('.preview > div').first().click()
  const block = viewer.getByRole('row', { name: /^Block 1/ })
  await expect(block).toContainText(/Block 1\s*78/)
  await set('trees', 'Smallest', '3')
  await editor.button('Run').click()
  await expect(block).toContainText(/Block 1\s*65/)
  await guide.getByRole('button', { name: 'Count by hand' }).click()
  await editor.step('by_hand').getByRole('button', { name: 'Set points' }).click()
  await viewer.getByRole('button', { name: 'Nothing here' }).last().click()
  await editor.button('Done').click()
  await editor.button('Run').click()
  await expect(message.filter({ hasText: 'This demo has no recording of these settings.' })).toBeVisible()

  await page.getByRole('link', { name: 'Measure green cover' }).click()
  await expect(page.getByRole('link', { name: 'Measure green cover' })).toHaveAttribute('aria-current', 'page')
  await editor.button('Run').click()
  await editor.allGreen(10)
  await guide.getByRole('button', { name: 'Report' }).click()
  await editor.step('report').locator('.preview > div').first().click()
  await expect(viewer.frameLocator('iframe').getByRole('heading', { name: 'Measure green cover' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Get Nodoscope' })).toHaveAttribute(
    'href',
    'https://nodoscope.github.io/docs/guide/install/',
  )

  site.close()
  expect(found).toEqual([])
  expect(problems).toEqual([])
  expect([...asked]).toEqual([new URL(site.address).host])
})
