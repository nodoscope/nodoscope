import { dirname, join } from 'node:path'
import type { Locator } from '@playwright/test'
import { DRAWING_NODES, expect, makeField, RUN, test } from './tools'

type Place = [number, number]

/**
 * From the field to the window, as long as all of the map is in sight. The field is 1,280 x 840 pixels large, its middle is
 * at 0, and on the map of 1,500 x 1,100 pixels it is turned by 8 degrees. See field.py.
 */
async function placesOn(picture: Locator): Promise<(x: number, y: number) => Place> {
  const box = await picture.boundingBox()
  if (!box) throw new Error('There is no picture')
  const scale = Math.min((box.width - 24) / 1500, (box.height - 24) / 1100)
  const [across, down] = [Math.cos(Math.PI / 22.5), Math.sin(Math.PI / 22.5)]
  return (x, y) => [
    box.x + box.width / 2 + scale * (x * across - y * down),
    box.y + box.height / 2 + scale * (x * down + y * across),
  ]
}

/** Nodoscope finds the 9 x 5 plants of each plot. Some of them stand exactly on its edge. */
async function countsAll(rows: Locator) {
  await expect(rows.locator('td:first-child')).toHaveText(['A1', 'A2', 'B1', 'B2'])
  await expect(rows.locator('td:nth-child(2)')).toHaveText(Array(4).fill(/^4[4-6]$/))
}

test('plots that the user draws, and a count by hand in some of them', async ({ editor, page }) => {
  await editor.open(makeField(editor.server.work, 'drawing'))
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const picture = viewer.locator('.picture')
  const regions = viewer.getByRole('list', { name: 'All regions' })
  const goTo = async (node: string) => {
    await viewer.locator('header').getByRole('button').first().click()
    await page.getByRole('menuitem', { name: node }).click()
  }

  await expect(editor.step('plots')).toContainText('nothing is drawn yet')
  await editor.step('plots').locator('.far').dblclick() // comes closer, because its button is too small from far away
  await editor.step('plots').getByRole('button', { name: 'Regions: Draw' }).click()
  await viewer.getByRole('button', { name: 'Get the image' }).click()
  await expect(picture).toHaveAccessibleName('1,500 × 1,100 px · 4 cm per pixel', RUN)

  // Around all four plots. They are 540 x 350 pixels large, 120 pixels apart in a row, and 70 between the rows.
  let at = await placesOn(picture)
  await page.mouse.click(...at(-600, -385))
  await expect(picture.getByRole('status')).toHaveText(/^Click at the other end of this side/)
  await page.mouse.dblclick(...at(600, -385)) // counts as one, and doesn't come closer
  await page.mouse.move(...at(590, 300))
  await expect(picture.getByText(/^4[78](\.\d+)? m × 27(\.\d+)? m$/)).toBeVisible()
  await page.mouse.click(...at(600, 385))
  await expect(picture).toHaveAccessibleName(/^1 region · /)
  await regions.getByRole('switch', { name: 'Divide into plots' }).click()
  for (const [name, value] of [
    ['Plots in a row', '2'],
    ['Between rows', '2.8'],
    ['Between plots', '4.8'],
  ] as const) {
    await regions.getByLabel(name, { exact: true }).fill(value)
    await page.keyboard.press('Enter')
  }
  await expect(regions.getByText(/^Each plot is 21\.\d+ m × 1[34](\.\d+)? m$/)).toBeVisible()
  for (const name of ['A1', 'A2', 'B1', 'B2']) await expect(picture.getByText(name, { exact: true })).toBeVisible()
  await expect(editor.step('plots').getByRole('button', { name: 'Regions: 1 region' })).toHaveText('1 region · 4 plots')

  // What the user has moved can be undone.
  const corner = await viewer.getByRole('button', { name: 'Corner 3' }).boundingBox()
  if (!corner) throw new Error('The corner has no grip')
  const size = regions.getByText(/m² · 4 plots$/)
  const before = await size.innerText()
  await page.mouse.move(corner.x + corner.width / 2, corner.y + corner.height / 2)
  await page.mouse.down()
  await page.mouse.move(corner.x - 40, corner.y - 30, { steps: 4 })
  await page.mouse.up()
  await expect(size).not.toHaveText(before)
  await page.keyboard.press('Control+z')
  await expect(size).toHaveText(before)

  await goTo('Count by hand')
  await expect(viewer.getByText('No points are set yet.')).toBeVisible()
  await viewer.getByRole('button', { name: 'Set points' }).first().click()
  await viewer.getByRole('button', { name: 'Get the regions' }).click()
  await expect(regions.getByRole('listitem')).toHaveCount(4, RUN)
  at = await placesOn(picture)
  // The first three plants of the first row, and one click too many.
  for (const x of [-570, -510, -450, -420]) await page.mouse.click(...at(x, -350))
  const plot = (name: string) => regions.getByRole('listitem').filter({ hasText: name })
  await expect(plot('A1')).toHaveText('A14')
  await page.waitForTimeout(500) // or it would be a double click
  await page.mouse.click(...at(-420, -350))
  await expect(plot('A1')).toHaveText('A13')
  await plot('B2').getByRole('button', { name: 'Nothing here' }).click()
  await expect(plot('B2')).toContainText('0')
  await expect(plot('A2')).toContainText('not counted')
  await viewer.getByRole('button', { name: 'Done' }).click()

  await editor.button('Run').click()
  await editor.allGreen(DRAWING_NODES)
  await viewer.getByRole('combobox', { name: 'Which of its results' }).selectOption({ label: 'Counts' })
  await expect(viewer.getByRole('table').getByRole('row')).toHaveText(['RegionCount', 'A13', 'B20'])
  await goTo('Count per region')
  await countsAll(viewer.getByRole('group', { name: 'Table of all regions' }).locator('tbody tr'))
})

test('plots that are in a file already come from there, and all wires stay', async ({ editor, page }) => {
  const field = makeField(editor.server.work, 'drawing')
  const plots = join(dirname(field), 'plots.geojson')
  editor.expected.push(/400 \(Bad Request\)/) // the page asks whether the file brings a workflow along. This one doesn't
  await editor.open(field)
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const [step, wires] = [editor.step('plots'), page.locator('.react-flow__edge')]
  await expect(wires).toHaveCount(12)

  // Dropped on the page, when the user was about to draw them.
  await step.locator('.far').dblclick()
  await step.getByRole('button', { name: 'Regions: Draw' }).click()
  await expect(viewer.getByRole('button', { name: 'Get the image' })).toBeVisible()
  await editor.drop(viewer, [plots])
  await expect(page.getByText('The regions come from plots.geojson now, so nobody has to draw them.')).toBeVisible()
  await expect(step).toContainText('Load regions')
  await expect(viewer.getByRole('button', { name: 'Get the image' })).toHaveCount(0)
  await page.keyboard.press('Control+z')
  await expect(step).toContainText('Draw regions by hand')

  // Chosen on the node, with the keyboard alone.
  await step.getByRole('button', { name: 'Regions: File…' }).focus()
  await page.keyboard.press('Enter')
  const files = page.getByRole('dialog', { name: 'Choose regions' })
  await files.getByRole('button', { name: /^plots\.geojson/ }).focus()
  await page.keyboard.press('Space')
  await files.getByRole('button', { name: 'Use this file' }).focus()
  await page.keyboard.press('Enter')
  await expect(files).toHaveCount(0)
  await expect(step.getByRole('button', { name: 'Regions: plots.geojson' })).toBeVisible()
  await expect(wires).toHaveCount(12)

  await editor.button('Run').click()
  await expect(editor.lit('done', 'cached')).toHaveCount(DRAWING_NODES - 1, RUN) // nobody has counted by hand
  await editor.step('count').locator('.preview div').first().click()
  await countsAll(viewer.getByRole('group', { name: 'Table of all regions' }).locator('tbody tr'))
})

test('a region can be drawn and changed with the keyboard alone', async ({ editor, page }) => {
  // On a slow computer, the first keys come before the browser has said how large the picture is.
  await page.addInitScript(() => {
    window.ResizeObserver = class extends ResizeObserver {
      override observe(element: Element, options?: ResizeObserverOptions) {
        if (element.matches('.picture')) setTimeout(() => super.observe(element, options), 3000)
        else super.observe(element, options)
      }
    }
  })
  await editor.open(makeField(editor.server.work, 'drawing'))
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const picture = viewer.locator('.picture')
  const press = async (...keys: string[]) => {
    for (const key of keys) await page.keyboard.press(key)
  }
  await editor.step('plots').getByRole('button', { name: 'Regions: Draw' }).focus()
  await press('Enter')
  const get = viewer.getByRole('button', { name: 'Get the image' })
  await expect(get.or(viewer.getByRole('application'))).toBeFocused() // the image may be there from the test before
  if (await get.isVisible()) await press('Enter')
  await expect(viewer.getByRole('application')).toBeFocused(RUN)

  // A triangle, with one corner that was wrong at first.
  await viewer.getByRole('button', { name: 'Other shape' }).focus()
  await press('Enter')
  await expect(viewer.getByRole('application')).toBeFocused()
  await press('Enter', 'Shift+ArrowRight', 'Shift+ArrowRight', 'Enter', 'Shift+ArrowDown', 'Enter', 'Backspace')
  await press('Shift+ArrowDown', 'Enter')
  await expect(picture).not.toHaveAccessibleName(/region/)
  await press('Enter') // on the last corner: the shape is finished
  await expect(picture).toHaveAccessibleName(/^1 region · /)
  const corners = viewer.getByRole('button', { name: /^Corner \d$/ })
  await expect(corners).toHaveCount(3)

  const size = viewer.getByRole('list', { name: 'All regions' }).getByText(/m²$/)
  const before = await size.innerText()
  await press('Tab')
  await expect(viewer.getByRole('button', { name: 'Move the region' })).toBeFocused()
  await corners.first().focus()
  await press('Shift+ArrowLeft')
  await expect(size).not.toHaveText(before)
  await press('Enter') // one more corner, which has the focus now
  await expect(corners).toHaveCount(4)
  await expect(corners.nth(1)).toBeFocused()
  await press('Delete')
  await expect(corners).toHaveCount(3)

  await press('Escape')
  await expect(corners).toHaveCount(0)
  await press('Control+z', 'Control+z', 'Control+z')
  await expect(size).toHaveText(before)
  await press('Control+z')
  await expect(picture).not.toHaveAccessibleName(/region/)
})
