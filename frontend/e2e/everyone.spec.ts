import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import axe from 'axe-core'
import { expect, FIELD_NODES, inspector, makeField, makeNetworks, makeSeeds, node, RUN, test } from './tools'

test('every screen can be read and used by everyone, in both themes', async ({ editor, page }) => {
  const { found, look } = inspector(page)
  await editor.open()
  await expect(page.getByRole('dialog', { name: 'Welcome to Nodoscope' })).toBeVisible()
  await page.evaluate(axe.source)
  await look('start')
  await editor.openTemplate('Count and measure nuclei', 14)
  await editor.button('Run').click()
  await editor.allGreen(14)
  await look('results from far away')
  await page.getByRole('toolbar', { name: 'Canvas tools' }).getByRole('button', { name: /%$/ }).click()
  await expect(page.locator('.react-flow')).not.toHaveAttribute('data-far')
  await look('nodes near by')
  await editor.button('Show the whole workflow').click()
  await expect(page.locator('.react-flow')).toHaveAttribute('data-far')

  await editor.button('Nodes').click()
  await look('list of nodes')
  await editor.button('What Report does').click()
  await look('what a node does')
  await editor.button('Runs').click()
  await look('list of runs')
  await editor.button('Runs').click()

  await page.keyboard.press('/')
  await page.keyboard.type('thre')
  await look('search')
  await page.keyboard.press('Escape')
  await editor.step('threshold').click({ button: 'right', position: { x: 60, y: 10 } })
  await look('menu')
  await page.keyboard.press('Escape')
  for (const [key, name] of [
    ['?', 'Help'],
    ['Control+Shift+s', 'Save the workflow'],
    ['Control+o', 'Open a workflow'],
  ] as const) {
    await page.keyboard.press(key)
    await expect(page.getByRole('dialog', { name })).toBeVisible()
    await look(name)
    await page.keyboard.press('Escape')
  }
  await editor.button('File and settings').click()
  await page.getByRole('menuitem', { name: 'Connect an AI assistant…' }).click()
  await page.getByText('LM Studio', { exact: true }).click()
  await expect(page.getByRole('link', { name: 'Add to LM Studio' })).toBeVisible()
  await look('an assistant')
  await page.keyboard.press('Escape')

  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  for (const id of ['sizes', 'summary', 'report']) {
    await editor.step(id).locator('.preview div').first().click()
    await look(`${id} in the viewer`)
  }
  const report = await page.request.get((await viewer.locator('iframe').getAttribute('src')) ?? '')
  const paper = await page.context().newPage()
  await paper.setContent(await report.text())
  await paper.evaluate(axe.source)
  await paper.evaluate(() => {
    for (const part of document.querySelectorAll('details')) part.open = true
  })
  await look('a report', paper)
  for (const place of ['', 'guide/editor/', 'nodes/threshold/', 'templates/count-plants/']) {
    await paper.goto(`/manual/${place}`)
    await paper.evaluate(axe.source)
    await look(`/manual/${place}`, paper)
  }
  await paper.close()
  await viewer.getByRole('combobox', { name: 'Which of its results' }).selectOption('PDF')
  await look('a file that only another program can open')
  await editor.button('Use the whole window').click()
  await look('wide viewer')

  await editor.open(makeField(editor.server.work))
  await page.evaluate(axe.source)
  await editor.button('Run').click()
  await editor.allGreen(FIELD_NODES)
  await editor.step('cover').locator('.preview div').first().click()
  await expect(page.locator('.picture').getByText('B2', { exact: true })).toBeVisible()
  await look('plots on a map')

  await editor.open(makeField(editor.server.work, 'drawing'))
  await page.evaluate(axe.source)
  const picture = viewer.locator('.picture')
  await editor.step('plots').locator('.far').dblclick()
  await editor.step('plots').getByRole('button', { name: 'Regions: Draw' }).click()
  await look('drawing, before there is an image')
  const get = viewer.getByRole('button', { name: 'Get the image' })
  if (await get.isVisible()) await get.click()
  await expect(picture).toBeVisible(RUN)
  await look('drawing, at the beginning')
  const box = await picture.boundingBox()
  if (!box) throw new Error('There is no picture')
  for (const [x, y] of [
    [0.3, 0.3],
    [0.7, 0.3],
    [0.7, 0.7],
  ] as const) {
    await page.mouse.click(box.x + x * box.width, box.y + y * box.height)
  }
  await viewer.getByRole('switch', { name: 'Divide into plots' }).click()
  await look('drawing plots')
  await viewer.locator('header').getByRole('button').first().click()
  await page.getByRole('menuitem', { name: 'Count by hand' }).click()
  await viewer.getByRole('button', { name: 'Set points' }).first().click()
  await look('counting by hand, before there are regions')
  await viewer.getByRole('button', { name: 'Get the regions' }).click()
  await expect(viewer.getByRole('list', { name: 'All regions' }).getByRole('listitem')).toHaveCount(8, RUN)
  await page.mouse.click(box.x + 0.4 * box.width, box.y + 0.4 * box.height)
  await viewer.getByRole('button', { name: 'Nothing here' }).last().click()
  await look('counting by hand')

  const { shapes, painting, photos } = makeNetworks(editor.server.work)
  await editor.open(shapes)
  await page.evaluate(axe.source)
  await expect(editor.button('Choose its file…')).toBeVisible()
  await look('a workflow without its model')
  await editor.step('find').getByRole('button', { name: 'Bright shapes' }).click()
  await look('models')
  await page.getByRole('dialog', { name: 'Choose a model' }).getByRole('button', { name: 'Add your own…' }).click()
  const wizard = page.getByRole('dialog', { name: 'Add a model' })
  await expect(wizard.getByRole('button', { name: /^dim\.onnx/ })).toBeVisible()
  await look('the file of a model')
  await wizard.getByRole('button', { name: /^dim\.onnx/ }).click()
  await expect(wizard.getByText(/^Of all usual ways/)).toBeVisible(RUN)
  await wizard.getByRole('radio', { name: /^Parts of large images/ }).check()
  await wizard.getByRole('textbox', { name: 'What it finds', exact: true }).fill('red\nred')
  for (const more of ['If boxes are wrong, missing or double', 'What others should know']) {
    await wizard.getByText(more).click()
    await look(`a model: ${more}`)
  }

  await editor.open() // This closes the wizard. The workflow is still there.
  await page.evaluate(axe.source)
  await editor.button('File and settings').click()
  await page.getByRole('menuitem', { name: 'New workflow' }).click()
  await expect(editor.steps).toHaveCount(0)
  await editor.drop(editor.canvas, [painting, ...photos])
  await expect(wizard.getByRole('img', { name: /3 classes$/ })).toBeVisible(RUN)
  await wizard.getByText("If the colours don't fit the image").click()
  await look('a model for pixels')
  await wizard.getByRole('button', { name: 'Compare all ways' }).click()
  await look('a model for pixels, in all usual ways')
  await wizard.getByRole('button', { name: 'Add and use it' }).click()
  await editor.button('Run').click()
  await editor.allGreen(2)
  await editor.step('segment_with_model').locator('.preview div').first().click()
  await viewer.getByRole('button', { name: 'class 2 1' }).click()
  await expect(viewer.getByRole('button', { name: 'Show all' })).toBeVisible()
  await look('classes in the viewer')

  const flight = join(editor.server.work, 'flight.nodoscope.json')
  const nodes = { map: node('stitch_photos', 0) }
  writeFileSync(flight, JSON.stringify({ nodoscope: 1, name: 'A flight', nodes, wires: [] }))
  await editor.open(flight)
  await page.evaluate(axe.source)
  const banner = page.getByRole('alert')
  await banner.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(banner).toContainText("Docker isn't running.")
  await look('a program that is missing')
  expect(found).toEqual([])
})

test('so can everything on the way to a count of own images', async ({ editor, page }) => {
  const photos = makeSeeds(editor.server.work)
  const { found, look } = inspector(page)
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await editor.open()
  await page.evaluate(axe.source)
  await page.getByText('Use your own images').click()
  await look('start with own images')
  await page.getByRole('button', { name: /^Count and measure objects/ }).click()
  const files = page.getByRole('dialog', { name: 'Choose images' })
  await files.getByRole('button', { name: 'slides', exact: true }).click()
  await expect(files).toContainText("3 other files can't be used here.")
  await look("files that can't be read")
  await page.keyboard.press('Escape')
  await expect(page.getByRole('region', { name: 'Guide' })).toContainText('Nothing is chosen in')
  await expect(viewer.getByRole('button', { name: 'Choose images' })).toBeVisible()
  await look('a workflow that waits for images')

  await editor.drop(editor.step('images'), photos)
  await editor.button('Run').click()
  await expect(page.getByText('Threshold has a warning.')).toBeVisible(RUN)
  await look('a warning')
  await viewer.getByRole('button', { name: /^IMG_1/ }).click()
  await page.getByRole('checkbox', { name: 'only the 4 with a warning' }).check()
  await look('images with a warning')
  await page.keyboard.press('Escape')

  await editor.button('Templates').click()
  await page.getByText('Try with sample images').click()
  await editor.openTemplate('Count and measure nuclei', 14)
  await editor.drop(editor.step('images'), photos)
  await expect(page.getByRole('alert')).toContainText('These are your own images')
  await look('own images in a workflow for samples')
  expect(found).toEqual([])
})
