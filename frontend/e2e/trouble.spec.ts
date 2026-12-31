import { copyFileSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import axe from 'axe-core'
import { type Editor, expect, inspector, node, RUN, SAMPLE, test, wire } from './tools'

/** A workflow that measures two images, in a new folder. */
function makeWorkflow(editor: Editor, name: string) {
  const folder = join(editor.server.work, name)
  mkdirSync(join(folder, 'images'), { recursive: true })
  for (const each of readdirSync(SAMPLE).slice(0, 2)) copyFileSync(join(SAMPLE, each), join(folder, 'images', each))
  const nodes = {
    load: node('load_images', 0, { source: 'images' }),
    find: node('threshold', 320, { limit: 200 }),
    measure: node('measure_objects', 640),
    count: node('summarise', 960),
  }
  const wires = [
    wire('load.image', 'find.image'),
    wire('find.labels', 'measure.labels'),
    wire('measure.objects', 'count.objects'),
  ]
  const file = join(folder, 'measure.nodoscope.json')
  writeFileSync(file, JSON.stringify({ nodoscope: 1, name: 'Measure', nodes, wires }))
  return { file, images: join(folder, 'images') }
}

/** What the user would send to somebody who helps. */
async function problemReport(page: Page): Promise<string> {
  const arrives = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Save a problem report' }).click()
  const report = await arrives
  expect(report.suggestedFilename()).toMatch(/^Nodoscope problem .*\.txt$/)
  return readFileSync(await report.path(), 'utf8')
}

test('a damaged image stops only its own way, and the user decides about the rest', async ({ editor, page }) => {
  const { file, images } = makeWorkflow(editor, 'with a damaged image')
  writeFileSync(join(images, 'broken.tif'), 'This is no image.')
  await editor.open(file)
  await expect(editor.steps).toHaveCount(4)
  await editor.button('Run').click()
  await expect(editor.step('count').locator('.step')).toHaveAttribute('data-light', 'incomplete', RUN)
  await expect(page.getByRole('status').getByText(/^Finished in .*, but 1 item failed\.$/)).toBeVisible()
  const load = editor.step('load')
  await expect(load.locator('.step')).toHaveAttribute('data-light', 'failed')
  await expect(load).toContainText('1 of 3 failed.')

  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await expect(viewer.getByRole('button', { name: /^broken/ })).toBeVisible() // it comes first
  await editor.step('measure').locator('.preview div').first().click()
  await expect(viewer).toContainText('There is no result, because Load images failed.')
  await viewer.getByRole('button', { name: 'Show why' }).click()
  await expect(viewer).toContainText(/broken\.tif/)

  await editor.step('count').getByRole('button', { name: 'Continue without it' }).click()
  await expect(editor.step('count').locator('.step')).toHaveAttribute('data-light', 'cached', RUN)
  await expect(editor.step('count')).toContainText('Made without broken.')
  await expect(editor.step('count').getByRole('row')).toHaveCount(3) // the names of the columns, and two images

  await page.reload() // the server and the page remember both
  await expect(editor.step('count')).toContainText('Made without broken.')
  await expect(load).toContainText('1 of 3 failed.')

  // Whoever helps can see what went wrong, but not where the user keeps the images.
  await editor.button('Help').click()
  const report = await problemReport(page)
  expect(report).toMatch(/^failed +load \(core\.load_images .*\): 2 done, 1 failed\n {4}broken: broken\.tif/m)
  expect(report).not.toContain(editor.server.work)
  await expect(page.getByRole('dialog').getByText(/^The problem report comes as a download\./)).toBeVisible()
})

test('a dialog says so if it cannot look at the folders of this computer', async ({ editor, page }) => {
  editor.expected.push(/403/)
  await page.addInitScript(() => localStorage.clear()) // no folder is remembered
  await page.route('**/api/places', (route) =>
    route.fulfill({
      status: 403,
      json: { message: 'Nobody may look here.', hint: 'Ask your administrator.', code: '' },
    }),
  )
  await editor.open()
  await page.getByRole('dialog').getByRole('button', { name: 'Open…' }).click()
  await expect(page.getByRole('dialog', { name: 'Open a workflow' }).getByRole('alert')).toContainText(
    'Nobody may look here.',
  )
})

test('a mistake of ours takes away only what it concerns, and the user gets on', async ({ editor, page }) => {
  editor.expected.push(/TypeError/)
  const { found, look } = inspector(page)
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await page.route('**/api/artifact/describe?*', (route) => route.fulfill({ json: { classes: 'no list' } }))
  await editor.open(makeWorkflow(editor, 'with our mistake').file)
  await editor.button('Run').click()
  await editor.allGreen(4)
  await editor.step('find').locator('.preview div').first().click()
  await expect(viewer.getByText("This can't be shown, because something went wrong in Nodoscope.")).toBeVisible()
  await page.evaluate(axe.source)
  await look('a result that cannot be shown')
  await editor.step('count').locator('.preview div').first().click() // everything else still works
  await expect(viewer.getByRole('table')).toBeVisible()
  const limit = editor.step('find').getByRole('textbox', { name: 'Limit' })
  await limit.fill('300')
  await limit.press('Enter')
  await page.unroute('**/api/artifact/describe?*')

  // Now something that takes the whole page with it.
  await page.route('**/api/nodes', async (route) => {
    const library = await (await route.fetch()).json()
    for (const info of library.nodes) delete info.inputs
    await route.fulfill({ json: library })
  })
  await page.reload()
  await expect(page.getByRole('heading', { name: 'This page has stopped' })).toBeVisible()
  await page.evaluate(axe.source)
  await look('a page that has stopped')
  expect(found).toEqual([])
  const report = await problemReport(page)
  expect(report.match(/^.* ERROR page: TypeError: /gm)?.length).toBeGreaterThanOrEqual(2) // with the one of the viewer
  await editor.button('Load again').click() // it doesn't help this time
  await expect(page.getByRole('heading', { name: 'This page has stopped' })).toBeVisible()

  await page.unroute('**/api/nodes')
  await editor.button('Begin with an empty canvas').click()
  await page.getByRole('dialog').getByRole('button', { name: 'Unsaved: Measure' }).click() // nothing is lost
  await expect(editor.steps).toHaveCount(4)
  await expect(limit).toHaveValue('300')
})

test('an address opens nothing by itself, because every website can send somebody to one', async ({ editor, page }) => {
  const { file } = makeWorkflow(editor, 'named in an address')
  await editor.open()
  await expect(page.getByRole('dialog', { name: 'Welcome to Nodoscope' })).toBeVisible()
  const asked: string[] = []
  page.on('request', (request) => asked.push(request.url()))
  await page.goto(`/?${new URLSearchParams({ open: file })}`)
  await expect(page.getByRole('dialog', { name: 'Welcome to Nodoscope' })).toBeVisible()
  await expect(page).toHaveURL('/')
  await expect(editor.steps).toHaveCount(0)
  expect(asked.filter((address) => address.includes('/api/workflow'))).toEqual([])
})

test('a workflow from somebody else names another computer', async ({ editor, page }) => {
  const { found, look } = inspector(page)
  const { file } = makeWorkflow(editor, 'from somebody else')
  // This computer itself, by the way that leads to others. Nothing has this name there.
  const share = process.platform === 'win32' ? '\\\\localhost\\nodoscope-test' : '/net/localhost/nodoscope-test'
  const flow = JSON.parse(readFileSync(file, 'utf8'))
  flow.nodes.load.params.source = join(share, 'photo.tif')
  writeFileSync(file, JSON.stringify(flow))
  await editor.open(file)
  await page.evaluate(axe.source)
  const banner = page.getByRole('alert').filter({ hasText: 'takes files from another computer: localhost' })
  await expect(banner).toContainText("Nodoscope hasn't contacted it yet.")
  await expect(editor.step('load')).toContainText('is on another computer, localhost.')
  await look('a workflow that names another computer')
  await banner.getByRole('button', { name: 'I know it' }).click()
  await expect(banner).toHaveCount(0)
  await expect(editor.step('load')).toContainText(/doesn't exist/)
  expect(found).toEqual([])
})
