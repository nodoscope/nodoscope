import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdirSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import type { ProgramInfo } from '../src/api/contracts.gen'
import { ROOT } from './server'
import { test as base, expect, node, RUN, wire } from './tools'

const FOLDER = join(process.env.NODOSCOPE_E2E ?? '', 'docker')

/** A stand-in for Docker. `tell` says what it should do. Afterwards it has done it. */
type Docker = { address: string; tell: (word: 'go' | 'stop') => Promise<void> }

const test = base.extend<object, { docker: Docker }>({
  docker: [
    // biome-ignore lint/correctness/noEmptyPattern: Playwright reads here what this needs, which is nothing
    async ({}, use) => {
      mkdirSync(FOLDER, { recursive: true })
      const words = ['run', '--no-sync', '--project', ROOT, 'python', join(import.meta.dirname, 'docker.py'), FOLDER]
      const process = spawn('uv', words, { stdio: ['pipe', 'pipe', 'inherit'] })
      const lines = createInterface({ input: process.stdout })
      const [address] = await once(lines, 'line')
      const tell = async (word: string) => {
        const done = once(lines, 'line')
        process.stdin.write(`${word}\n`)
        await done
      }
      await use({ address, tell })
      const ended = once(process, 'exit')
      process.stdin.end()
      await ended
    },
    { scope: 'worker' },
  ],
  /** OpenDroneMap should be at a port where nobody is yet. */
  environment: [
    async ({ docker }, use) => {
      const free = createServer().listen(0, '127.0.0.1')
      await once(free, 'listening')
      const place = free.address()
      const port = typeof place === 'object' && place?.port
      free.close()
      await use({ DOCKER_HOST: docker.address, NODOSCOPE_NODEODM: `http://127.0.0.1:${port}` })
    },
    { scope: 'worker' },
  ],
})

/** A workflow that makes a map of four photos. If there is such a map already, it needs no program. */
function makeFlight(settings = {}): string {
  const file = join(FOLDER, 'map.nodoscope.json')
  const nodes = { photos: node('load_images', 0, { source: 'flight' }), map: node('stitch_photos', 360, settings) }
  const wires = [wire('photos.image', 'map.photos')]
  writeFileSync(file, JSON.stringify({ nodoscope: 1, name: 'A map', nodes, wires }))
  return file
}

test('OpenDroneMap starts after a click, and makes a map', async ({ docker, editor, page }) => {
  await editor.open(makeFlight())
  const banner = page.getByRole('alert')
  await expect(banner).toContainText("This workflow needs OpenDroneMap, which isn't running")
  await expect(banner).toContainText(/The first time, 80\d MB|74\d MB are downloaded/)

  await banner.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(banner).toContainText('OpenDroneMap is starting')
  await expect(banner).toContainText(/(30|401) MB of/)
  await page.reload() // it goes on
  await expect(banner).toContainText('OpenDroneMap is starting')
  await docker.tell('go')
  await expect(banner).toHaveCount(0, RUN)

  await editor.button('Run').click()
  await editor.allGreen(2)
  await editor.step('map').locator('.preview div').first().click()
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await expect(viewer).toContainText('40 × 30')
  await expect(viewer).toContainText('Made from 4 images') // instead of the name of one of them
  await expect(editor.step('map')).toContainText('2 cm per pixel')

  await docker.tell('stop')
  await expect(banner).toHaveCount(0) // the map is there, so nobody needs it now
  const size = editor.step('map').getByRole('textbox', { name: 'Pixel size' })
  await size.fill('5')
  await size.press('Enter')
  await expect(banner).toContainText("This workflow needs OpenDroneMap, which isn't running")
  await editor.button('Run').click()
  await expect(editor.step('map').locator('.step')).toHaveAttribute('data-light', 'failed', RUN)
  await expect(editor.step('map')).toContainText("OpenDroneMap isn't running.")
  await banner.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(banner).toHaveCount(0, RUN) // nothing has to be downloaded any more
  await editor.button('Run').click()
  await editor.allGreen(2)
})

/** The server's own answers are in tests/server/test_programs.py. No test installs anything on this computer. */
test('on Windows, OpenDroneMap is installed after a click', async ({ editor, page }) => {
  let program: ProgramInfo = {
    id: 'opendronemap',
    title: 'OpenDroneMap',
    page: 'https://opendronemap.org',
    licence: 'AGPL-3.0',
    bytes: 244_864_104,
    state: 'missing',
    installs: true,
    step: null,
    done: 0,
    message: '',
    get: '',
    startable: true,
  }
  const clicks: string[] = []
  await page.route('**/api/programs/opendronemap', async (route) => {
    if (route.request().method() === 'POST') {
      clicks.push(program.state)
      program = { ...program, state: 'loading', step: 'download', message: '', done: 100_000_000 }
    }
    await route.fulfill({ json: program })
  })
  /** The page asks again when the user comes back to it. */
  const now = async (changes: Partial<ProgramInfo>) => {
    program = { ...program, ...changes }
    await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  }

  await editor.open(makeFlight({ size: 7 }))
  const banner = page.getByRole('alert')
  await expect(banner).toContainText("This workflow needs OpenDroneMap, which isn't installed yet")
  await expect(banner).toContainText('installed only for you. The download has 245 MB. Licence: AGPL-3.0')
  expect(clicks).toEqual([]) // nothing happens by itself
  await banner.getByRole('button', { name: 'Install', exact: true }).click()
  await expect(banner).toContainText('OpenDroneMap is being installed')
  await expect(banner).toContainText('100 MB of 245 MB')
  await now({ step: 'install' })
  await expect(banner).toContainText('This takes a minute or two')
  await expect(banner.getByRole('button')).toHaveCount(0)

  await now({
    state: 'failed',
    step: null,
    message: "OpenDroneMap couldn't be installed. Its installer ended with the code 5.",
  })
  await expect(banner).toContainText('Its installer ended with the code 5.')
  await banner.getByRole('button', { name: 'Try again', exact: true }).click()
  await expect(banner).toContainText('OpenDroneMap is being installed')
  await now({ state: 'here', step: null })
  await expect(banner).toHaveCount(0)
  expect(clicks).toEqual(['missing', 'failed'])
})
