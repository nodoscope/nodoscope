import { type Editor, expect, RUN, test } from './tools'

/** Double-click the canvas, type a part of a name, press Enter. */
async function add({ page, canvas }: Editor, text: string, x: number, y: number) {
  await canvas.dblclick({ position: { x, y } })
  await page.getByRole('combobox', { name: 'Search nodes' }).fill(text)
  await page.keyboard.press('Enter')
}

/** Pull a wire out of an output and let go of it somewhere on the canvas. */
async function pull({ page, step, canvas }: Editor, from: string, port: RegExp, x: number, y: number) {
  const start = await step(from).getByLabel(port).boundingBox()
  const area = await canvas.boundingBox()
  if (!start || !area) throw new Error('Nothing to pull')
  await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2)
  await page.mouse.down()
  await page.mouse.move(area.x + x, area.y + y, { steps: 8 })
  await page.mouse.up()
}

test('a workflow made by hand, saved and opened again', async ({ editor, page }) => {
  await editor.open()
  await editor.button('Empty canvas').click()
  await add(editor, 'load im', 80, 80)
  await expect(editor.step('load_images')).toBeVisible()

  // The sample that comes with Nodoscope is offered as a place.
  await editor.step('load_images').getByRole('button', { name: 'Choose images' }).click()
  await page.getByRole('button', { name: /^Five images of cell nuclei/ }).click()
  await page.getByRole('button', { name: 'images', exact: true }).click()
  await page.getByRole('button', { name: 'Use this folder (5 files)' }).click()
  await expect(editor.step('load_images')).toContainText('Sample: nuclei-5/images')

  // A wire that is dropped on the canvas finds the nodes that fit.
  await pull(editor, 'load_images', /^Output Image/, 440, 120)
  await expect(page.getByRole('option', { name: 'Threshold' })).toBeVisible()
  await expect(page.getByRole('option', { name: 'Summarise' })).toHaveCount(0)
  await page.getByRole('option', { name: 'Threshold' }).click()
  await expect(editor.wires).toHaveCount(1)

  // A click in the list continues from the selected node.
  await page
    .getByRole('region', { name: 'Nodes' })
    .getByRole('button', { name: 'Measure objects', exact: true })
    .click()
  await expect(editor.steps).toHaveCount(3)
  await expect(editor.wires).toHaveCount(2)

  await page.keyboard.press('Control+z')
  await expect(editor.steps).toHaveCount(2)
  await page.keyboard.press('Control+y')
  await expect(editor.steps).toHaveCount(3)
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.press('ControlOrMeta+c')
  await page.keyboard.press('ControlOrMeta+v')
  await expect(editor.steps).toHaveCount(6)
  await expect(editor.wires).toHaveCount(4)
  await page.keyboard.press('Delete')
  await expect(editor.steps).toHaveCount(3)

  await page.keyboard.press('Control+Enter')
  await editor.allGreen(3)
  await expect(editor.step('measure_objects')).toContainText('objects')

  await page.keyboard.press('Control+s')
  const save = page.getByRole('dialog', { name: 'Save the workflow' })
  await save.getByRole('button', { name: 'Type a path' }).click()
  await save.getByRole('textbox', { name: 'Path of a folder' }).fill(editor.server.work)
  await page.keyboard.press('Enter')
  await save.getByRole('textbox', { name: 'Name' }).fill('made by hand')
  await editor.button('Save').click()
  await expect(page.getByText('Saved as made by hand.nodoscope.json')).toBeVisible()
  const before = await editor.drawn()

  await editor.button('File and settings').click()
  await page.getByRole('menuitem', { name: 'New workflow' }).click()
  await expect(editor.steps).toHaveCount(0)
  await editor.button('File and settings').click()
  await page.getByRole('menuitem', { name: 'made by hand' }).click()
  await expect(editor.steps).toHaveCount(3)
  await editor.allGreen(3)
  await expect.poll(() => editor.drawn(), RUN).toEqual(before)
})
