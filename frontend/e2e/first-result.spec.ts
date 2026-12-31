import { readdirSync } from 'node:fs'
import { join } from 'node:path'
import { setTimeout as pause } from 'node:timers/promises'
import { expect, RUN, test } from './tools'

const TEMPLATE = 'Count and measure nuclei'
const NODES = 14

test('a new user runs a finished workflow, and a reload in the middle loses nothing', async ({ editor, page }) => {
  await editor.open()
  await expect(page.getByRole('dialog', { name: 'Welcome to Nodoscope' })).toBeVisible()
  await editor.openTemplate(TEMPLATE, NODES)
  const earlier = await editor.runs()
  await editor.button('Run').click()
  await expect(editor.lit('running').first()).toBeVisible()
  await page.reload()
  await expect(editor.steps).toHaveCount(NODES)
  await editor.allGreen(NODES)
  await expect(editor.step('measure').getByText('155 objects')).toBeVisible()
  await expect(editor.step('summary').getByRole('cell', { name: 'D06_s8' })).toBeVisible()
  expect(await editor.runs()).toHaveLength(earlier.length + 1) // the reload didn't start another one
})

test('a setting is tried on one image before all of them run', async ({ editor, page }) => {
  await editor.open()
  await editor.openTemplate(TEMPLATE, NODES)
  await editor.button('Run').click()
  await editor.allGreen(NODES)

  const adjust = editor.step('threshold').getByRole('textbox', { name: 'Adjust' })
  await adjust.fill('0.9')
  await adjust.press('Enter')
  await expect(editor.lit('stale')).toHaveCount(11) // all that come after it, and nothing else
  await expect(editor.step('images').locator('.step')).toHaveAttribute('data-light', 'cached')
  await expect(editor.step('split')).toContainText('from before the change')

  await editor.button('Try on this image').click()
  await expect(editor.step('summary')).toContainText('only this image', RUN)
  await expect(editor.step('split')).not.toContainText('from before the change')
  await expect(editor.step('split').locator('.step')).toHaveAttribute('data-light', 'stale') // four images are missing
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await expect(viewer.getByRole('button', { name: /1 of 5$/ })).toBeVisible() // the others can still be looked at
  await viewer.getByRole('button', { name: 'Next image' }).click()
  for (const id of ['split', 'summary']) {
    await expect(editor.step(id)).toContainText('from before the change') // it wasn't tried on this one
    await expect(editor.step(id)).not.toContainText('only this image')
  }

  await page.keyboard.press('Control+z')
  await editor.allGreen(NODES) // the old results are still there
})

test('results are saved where the user wants them, and a workflow without results runs first', async ({
  editor,
  page,
}) => {
  await editor.open()
  await editor.openTemplate(TEMPLATE, NODES)
  await editor.button('More ways to run').click()
  await page.getByRole('menuitem', { name: 'Save results…' }).click()
  const dialog = page.getByRole('dialog', { name: 'Save the results' })
  const name = dialog.getByRole('textbox', { name: 'Name' })
  await expect(name).toHaveValue(/^Count and measure nuclei-results/)
  const folder = join(editor.server.work, await name.inputValue())
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText(`The results are in ${folder}`)).toBeVisible(RUN)
  const files = readdirSync(folder)
  expect(files).toEqual(expect.arrayContaining(['run.json', 'counts per image.xlsx', 'report.pdf', 'Pictures']))
  expect(files).toHaveLength(8)
})

test('a chart that is dropped on the page brings its workflow back', async ({ editor, page }) => {
  // The lights are much quicker than the results, as on a slow computer. Whoever waits for a node must not get old ones.
  let arrive = () => {}
  let held: Promise<void> | null = new Promise((done) => {
    arrive = done
  })
  await page.route('**/api/results/*/item*', async (route) => {
    await (held ?? pause(500))
    await route.continue()
  })
  await editor.open()
  await editor.openTemplate(TEMPLATE, NODES)
  await editor.button('Run').click()
  await expect(editor.lit('done', 'cached')).toHaveCount(NODES, RUN)
  const chart = editor.step('sizes')
  const values = chart.getByLabel('Values', { exact: true })
  const groups = chart.getByLabel('Groups', { exact: true })
  await groups.fill('it') // the columns of the table aren't known yet, so a name can be typed
  arrive()
  held = null
  await editor.allGreen(NODES)
  await expect(values.getByRole('option')).not.toHaveCount(0)
  await expect(groups).toHaveValue('it') // and now they are, but nobody takes the field away from under the fingers
  await groups.press('Escape')
  await values.focus()
  await expect(values.getByRole('option', { name: 'item' })).toHaveCount(0)
  await groups.selectOption('item') // a small chart for each image
  await editor.button('Run').click()
  await editor.allGreen(NODES)
  const before = await editor.drawn()
  const waiting = page.waitForEvent('download')
  await chart.getByRole('link', { name: 'Download' }).click()
  const download = await waiting
  const picture = join(editor.server.work, download.suggestedFilename())
  await download.saveAs(picture)

  await page.getByRole('button', { name: 'File and settings' }).click()
  await page.getByRole('menuitem', { name: 'New workflow' }).click()
  await expect(editor.steps).toHaveCount(0)
  await editor.drop(editor.canvas, [picture])
  await expect(editor.steps).toHaveCount(NODES)
  await editor.allGreen(NODES)
  await expect.poll(() => editor.drawn(), RUN).toEqual(before)
})
