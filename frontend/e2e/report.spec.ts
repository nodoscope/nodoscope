import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Locator } from '@playwright/test'
import { expect, node, RUN, SAMPLE, test, wire } from './tools'

/** Two results, two pictures and a report that has none of them yet. All ports are in sight. */
function unfinished(folder: string): string {
  const nodes = {
    images: node('load_images', 0, { source: SAMPLE }),
    find: node('threshold', 300, { limit: 200 }),
    measure: node('measure_objects', 600),
    counts: node('summarise', 900),
    sizes: node('histogram', 900, {}, 420),
    report: node('report', 1300, { title: 'My cells' }),
  }
  const wires = [
    wire('images.image', 'find.image'),
    wire('find.labels', 'measure.labels'),
    wire('measure.objects', 'counts.objects'),
    wire('measure.objects', 'sizes.table'),
  ]
  const file = join(folder, 'unfinished.nodoscope.json')
  writeFileSync(file, JSON.stringify({ nodoscope: 1, name: 'Cells', nodes, wires }))
  return file
}

test('one input takes the wires of several nodes, with the mouse and with the keyboard', async ({ editor, page }) => {
  await editor.open(unfinished(editor.server.work))
  await expect(editor.wires).toHaveCount(4)
  const report = editor.step('report')
  const port = (step: Locator, name: string) => step.locator(`[data-handleid="${name}"]`)
  const middle = async (part: Locator) => {
    const box = await part.boundingBox()
    if (!box) throw new Error('There is no such port')
    return [box.x + box.width / 2, box.y + box.height / 2] as const
  }
  const draw = async (from: Locator, to: Locator) => {
    await page.mouse.move(...(await middle(from)))
    await page.mouse.down()
    await page.mouse.move(...(await middle(to)), { steps: 5 })
    await page.mouse.up()
  }
  const tables = port(report, 'tables')
  await draw(port(editor.step('counts'), 'table'), tables)
  await expect(editor.wires).toHaveCount(5)
  await draw(port(editor.step('counts'), 'table'), tables) // the same wire again
  await expect(editor.wires).toHaveCount(5)

  await report.focus()
  for (const [name, wires] of [
    ['Tables from Measure objects', 6],
    ['Pictures and charts from Histogram', 7],
  ] as const) {
    await page.keyboard.press('Shift+F10')
    await page.keyboard.type('connect')
    await page.keyboard.press('Enter')
    const entry = page.getByRole('menuitemcheckbox', { name })
    await expect(entry).toBeChecked({ checked: false })
    await entry.press('Enter')
    await expect(editor.wires).toHaveCount(wires)
  }
  await expect(port(report, 'tables')).toHaveAttribute('data-several', 'true')

  await editor.button('Run').click()
  await editor.allGreen(6)
  await report.locator('.preview div').first().click()
  const page_ = page.frameLocator('iframe[title="report.html"]')
  await expect(page_.getByRole('heading', { name: 'My cells' })).toBeVisible(RUN)
  await expect(page_.getByText('Not validated')).toBeVisible()
  await expect(page_.getByRole('region', { name: /Summarise/ }).first()).toBeVisible()
  await expect(page_.getByRole('img')).toHaveCount(1)
})

test('a report says how the result was checked, and brings its workflow back', async ({ editor, page }) => {
  await editor.open()
  await editor.openTemplate('Count and measure nuclei', 14)
  await editor.button('Run').click()
  await editor.allGreen(14)
  const before = await editor.drawn()
  await editor.step('report').locator('.preview div').first().click()
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const report = page.frameLocator('iframe[title="report.html"]')
  await expect(report.getByText('Checked against objects that a person had marked')).toBeVisible()
  await expect(
    report.getByText(/^In 5 images, a person had marked 565 objects\. 508 of them were found /),
  ).toBeVisible()

  const files: string[] = []
  const download = async () => {
    const waiting = page.waitForEvent('download')
    await viewer.getByRole('link', { name: 'Download' }).click()
    const result = await waiting
    const file = join(editor.server.work, result.suggestedFilename())
    await result.saveAs(file)
    files.push(file)
  }
  for (const kind of ['Web page', 'PDF']) {
    await viewer.getByRole('combobox', { name: 'Which of its results' }).selectOption(kind)
    await download()
  }
  await editor.step('save_counts').locator('.preview div').first().click()
  await expect(viewer.getByRole('group', { name: 'counts per image.xlsx' })).toBeVisible()
  await download()
  for (const file of files) {
    await page.getByRole('button', { name: 'File and settings' }).click()
    await page.getByRole('menuitem', { name: 'New workflow' }).click()
    await expect(editor.steps).toHaveCount(0)
    await editor.drop(editor.canvas, [file])
    await editor.allGreen(14)
    await expect.poll(() => editor.drawn(), RUN).toEqual(before)
  }
})
