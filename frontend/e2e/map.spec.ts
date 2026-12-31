import { expect, FIELD_NODES, makeField, pixelsOf, test } from './tools'

type Box = { x: number; y: number; width: number; height: number }

/** Of everything that was found. */
const YELLOW = [240, 228, 66] as const

const overlap = (a: Box, b: Box) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height

test('a workflow without places is put in order, and "Tidy up" does it again', async ({ editor, page }) => {
  await editor.open(makeField(editor.server.work))
  await expect(editor.steps).toHaveCount(FIELD_NODES)
  const boxes = () =>
    editor.steps.evaluateAll((steps) =>
      steps.map((step) => {
        const { x, y, width, height } = step.getBoundingClientRect()
        return { id: (step as HTMLElement).dataset.id, x, y, width, height }
      }),
    )
  await expect.poll(async () => (await boxes()).every(({ width }) => width > 0)).toBe(true)
  const places = await boxes()
  for (const [at, box] of places.entries()) {
    expect(places.slice(at + 1).filter((other) => overlap(box, other))).toEqual([])
  }

  const tidyUp = async () => {
    await editor.canvas.click({ button: 'right', position: { x: 12, y: 12 } })
    await page.getByRole('menuitem', { name: 'Tidy up' }).click()
  }
  await tidyUp() // now that the page knows how high each node is
  const drawn = await editor.drawn()
  const step = editor.step('green')
  await step.hover({ position: { x: 20, y: 8 } }) // waits until it stands still
  const box = await step.boundingBox()
  if (!box) throw new Error('There is no such node')
  await page.mouse.down()
  await page.mouse.move(box.x + 220, box.y + 258, { steps: 6 })
  await page.mouse.up()
  expect(await editor.drawn()).not.toEqual(drawn)
  await tidyUp()
  await expect.poll(() => editor.drawn()).toEqual(drawn)
  await page.keyboard.press('Control+z')
  await expect.poll(() => editor.drawn()).not.toEqual(drawn)
})

test('plots on a map have names, colours and values, and the pointer has a place on the ground', async ({
  editor,
  page,
}) => {
  await editor.open(makeField(editor.server.work))
  await editor.button('Run').click()
  await editor.allGreen(FIELD_NODES)
  await editor.step('cover').locator('.preview div').first().click()

  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const picture = viewer.locator('.picture')
  await expect(picture).toHaveAccessibleName('4 regions · 1,500 × 1,100 px · 4 cm per pixel')
  for (const name of ['A1', 'A2', 'B1', 'B2']) {
    await expect(picture.getByText(name, { exact: true })).toBeVisible()
  }
  // The plants have a radius of 13 pixels on the left and 20 on the right, one on each 60 x 70 pixels.
  const rows = viewer.getByRole('group', { name: 'Table of all regions' }).locator('tbody tr')
  await expect(rows).toHaveCount(4)
  await expect(rows.filter({ hasText: 'A1' })).toContainText(/12\.[4-8]/)
  await expect(rows.filter({ hasText: 'B2' })).toContainText(/(29\.[7-9]|30|30\.[01])/)
  await viewer.getByRole('combobox', { name: 'Colours' }).selectOption({ label: 'Cover (%)' })

  const name = await picture.getByText('A2', { exact: true }).boundingBox()
  if (!name) throw new Error('The name has no place')
  await page.mouse.move(name.x + name.width / 2, name.y + name.height / 2)
  await expect(picture.getByText(/^A2 · /)).toBeVisible()
  await expect(picture.getByText(/^41\.36\d+° N, 3\.95\d+° W$/)).toBeVisible()
  await page.mouse.click(name.x + name.width / 2, name.y + name.height / 2)
  await expect(viewer.locator('tr[aria-current]')).toContainText('A2')
})

test('plots show what was counted in them, as long as they are visible', async ({ editor, page }) => {
  await editor.open(makeField(editor.server.work))
  await editor.button('Run').click()
  await editor.allGreen(FIELD_NODES)
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const picture = viewer.locator('.picture')
  const lines = () => pixelsOf(picture, YELLOW)
  await editor.step('cover').locator('.preview div').first().click()
  await editor.button('Use the whole window').click()
  await expect(picture).toHaveAccessibleName(/^4 regions/)
  await expect.poll(lines).toBeGreaterThan(500) // the outlines of the plots alone
  const plots = await lines()

  await page.keyboard.press('Escape')
  await editor.step('count').locator('.preview div').first().click()
  await editor.button('Use the whole window').click()
  await expect.poll(lines).toBeGreaterThan(3 * plots)
  const all = await lines()

  // Colours by the name of a plot, so that each can be hidden. The first of these colours is yellow too.
  await viewer.getByRole('combobox', { name: 'Colours' }).selectOption('Region')
  await viewer.getByRole('button', { name: /^A1/ }).click()
  await expect(picture.getByText('A1', { exact: true })).toHaveCount(0)
  await expect.poll(lines).toBeLessThan(0.85 * all)
  expect(await lines()).toBeGreaterThan(plots)
})
