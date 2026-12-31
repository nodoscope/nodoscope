import type { Locator } from '@playwright/test'
import { expect, GREEN, makeNetworks, pixelsOf, RED, RUN, test } from './tools'

/** A colour of a photo below the colour of a class, as strong as it is painted in a wizard or in the viewer. */
async function below(photo: readonly number[], group: Locator) {
  const text = await group
    .locator('span')
    .first()
    .evaluate((swatch) => getComputedStyle(swatch).backgroundColor)
  const paint = text.match(/\d+/g)?.map(Number) ?? []
  const share = 100 / 255
  const [r = 0, g = 0, b = 0] = photo.map((value, at) => value * (1 - share) + (paint[at] ?? 0) * share)
  return [r, g, b] as const
}

test('a network of the user: dropped, described and used, although nobody knows how it wants its images', async ({
  editor,
  page,
}) => {
  const { dim, photos } = makeNetworks(editor.server.work)
  await editor.open()
  await page.keyboard.press('Escape')
  await editor.drop(editor.canvas, [dim, ...photos])

  // The program tries it with the photos that came along, and finds out by itself that this one wants 0 to 255.
  const wizard = page.getByRole('dialog', { name: 'Add a model' })
  await expect(wizard.getByText(/^Of all usual ways, this one worked best with .+ 0 and 255/)).toBeVisible(RUN)
  await expect(wizard.getByRole('img', { name: 'photo_0.png: 3 objects' })).toBeVisible()
  const add = wizard.getByRole('button', { name: 'Add and use it' })
  await wizard.getByRole('textbox', { name: 'Name', exact: true }).fill('Coloured shapes')
  const names = wizard.getByRole('textbox', { name: 'What it finds', exact: true })
  await expect(names).toHaveValue('class 0\nclass 1\nclass 2')
  await names.fill('red\nred\nblue')
  await expect(names).toHaveAccessibleDescription(/^red is there twice/)
  await expect(add).toBeDisabled()
  await names.fill('red\n\nblue') // the green ones are no result
  await expect(wizard.getByRole('img', { name: 'photo_0.png: 2 objects' })).toBeVisible()
  await add.click()

  await expect(wizard).toHaveCount(0)
  await expect(editor.steps).toHaveCount(2)
  await expect(editor.wires).toHaveCount(1)
  const node = editor.step('detect_objects')
  await expect(node.getByRole('button', { name: 'Coloured shapes' })).toBeVisible()
  await editor.button('Run').click()
  await editor.allGreen(2)
  await node.locator('.preview div').first().click()
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await expect(viewer.locator('.picture')).toHaveAccessibleName(/^2 objects · 320 × 320 px/)
  const rows = viewer.getByRole('group', { name: /^Table/ }).locator('tbody tr')
  await expect(rows).toHaveCount(2)
  await expect(rows.filter({ hasText: 'red' })).toHaveCount(1)
  await expect(rows.filter({ hasText: 'blue' })).toHaveCount(1)
})

test('a template that needs a model says so before and after somebody opens it', async ({ editor, page }) => {
  await editor.open()
  const card = page.getByRole('button', { name: /^Count animals in photos/ })
  await expect(card).toHaveText(/10 nodes · 41\.5 MB to download$/)
  await card.click()
  await expect(editor.steps).toHaveCount(10)
  await expect(page.getByText("D-FINE S, the model of this workflow, isn't on this computer yet")).toBeVisible()
  await expect(page.getByText('41.5 MB from huggingface.co, licence: Apache-2.0')).toBeVisible()
  await expect(editor.button('Download')).toBeEnabled()
})

test('a workflow brings its model along, except for the file, and only the right one will do', async ({
  editor,
  page,
}) => {
  const { shapes } = makeNetworks(editor.server.work)
  await editor.open(shapes)
  await expect(editor.steps).toHaveCount(2)
  await expect(page.getByText("Bright shapes, the model of this workflow, isn't on this computer yet")).toBeVisible()
  await editor.button('Choose its file…').click()
  const dialog = page.getByRole('dialog', { name: 'Choose the file of Bright shapes' })
  await dialog.getByRole('button', { name: /^dim\.onnx/ }).click()
  await expect(dialog.getByRole('alert')).toContainText("This isn't the file of Bright shapes.", RUN)
  await dialog.getByRole('button', { name: /^bright\.onnx/ }).click()
  await expect(dialog).toHaveCount(0, RUN)
  await expect(editor.button('Choose its file…')).toHaveCount(0)
  await editor.button('Run').click()
  await editor.allGreen(2)
  await expect(editor.step('find').locator('.preview')).toContainText('3 objects')

  // It can be described in another way, and then its results are old ones.
  await editor.button('Models').click()
  const models = page.getByRole('dialog', { name: 'Models' })
  await models.getByRole('button', { name: /^Bright shapes/ }).click()
  await models.getByRole('button', { name: 'Change its description…' }).click()
  const wizard = page.getByRole('dialog', { name: 'Describe Bright shapes' })
  await expect(wizard.getByRole('img', { name: /3 objects$/ })).toBeVisible(RUN)
  const score = wizard.getByRole('textbox', { name: 'Lowest score' })
  await score.fill('0.9')
  await score.press('Enter')
  await expect(wizard.getByRole('img', { name: /0 objects$/ })).toBeVisible()
  await wizard.getByRole('button', { name: 'Save' }).click()
  await models.getByRole('button', { name: 'Close' }).last().click()
  await expect(editor.lit('stale')).toHaveCount(1)
})

test('a network of the user for pixels: painted at once, compared in all usual ways, and used', async ({
  editor,
  page,
}) => {
  const { painting, photos } = makeNetworks(editor.server.work)
  await editor.open()
  await page.keyboard.press('Escape')
  await editor.drop(editor.canvas, [painting, ...photos])

  const wizard = page.getByRole('dialog', { name: 'Add a model' })
  await expect(wizard.getByText(/^Of all usual ways, this one worked best with 4 images: .+ 0 and 255,/)).toBeVisible(
    RUN,
  )
  const picture = wizard.getByRole('img', { name: 'photo_0.png: 3 classes' })
  await expect(picture).toBeVisible()
  const names = wizard.getByRole('textbox', { name: 'What it finds', exact: true })
  await expect(names).toHaveValue('\nclass 1\nclass 2\nclass 3') // the first one is the background
  const shares = wizard.getByRole('listitem')
  const [first, second] = [shares.filter({ hasText: 'class 1' }), shares.filter({ hasText: 'class 2' })]
  await expect(first).toHaveText(/^class 1\d(\.\d)? %$/)
  await expect.poll(async () => pixelsOf(picture, await below(RED, first))).toBeGreaterThan(500)
  expect(await pixelsOf(picture, await below(GREEN, second))).toBeGreaterThan(500)

  // With blue first, whatever is red looks blue to it. Only a person sees that this can't be right.
  const compare = wizard.getByRole('button', { name: 'Compare all ways' })
  await compare.click()
  const list = wizard.getByRole('list', { name: 'Which picture is right?' })
  const ways = list.getByRole('button')
  await expect(ways).toHaveCount(8)
  await expect(list.getByRole('button', { pressed: true })).toHaveAccessibleName('0 and 255 red, green, blue')
  await ways.nth(5).focus()
  await page.keyboard.press('Enter')
  await expect(compare).toBeFocused()
  await expect
    .poll(async () => pixelsOf(picture, await below(RED, shares.filter({ hasText: 'class 3' }))))
    .toBeGreaterThan(500)
  await compare.click()
  await ways.nth(1).click()
  await names.fill('\nred\n\nblue') // the green ones are no result
  const named = wizard.getByRole('img', { name: 'photo_0.png: 2 classes' })
  await expect
    .poll(async () => pixelsOf(named, await below(RED, shares.filter({ hasText: 'red' }))))
    .toBeGreaterThan(500)
  await wizard.getByRole('button', { name: 'Add and use it' }).click()

  await expect(wizard).toHaveCount(0)
  await expect(editor.steps).toHaveCount(2)
  await expect(editor.wires).toHaveCount(1)
  await editor.button('Run').click()
  await editor.allGreen(2)
  await editor.step('segment_with_model').locator('.preview div').first().click()
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await expect(viewer.locator('.picture')).toHaveAccessibleName(/^2 objects · 320 × 320 px/)
  await expect(viewer.getByRole('button', { name: 'red 1' })).toBeVisible()
  await expect(viewer.getByRole('button', { name: 'blue 1' })).toBeVisible()
})

test('a network that says of every pixel what it is: a colour for each class, and any of them can be hidden', async ({
  editor,
  page,
}) => {
  const { pixels } = makeNetworks(editor.server.work)
  await editor.open(pixels)
  await editor.button('Choose its file…').click()
  const dialog = page.getByRole('dialog', { name: 'Choose the file of Colours of pixels' })
  await dialog.getByRole('button', { name: /^sorting\.onnx/ }).click()
  await expect(dialog).toHaveCount(0, RUN)
  await editor.button('Run').click()
  await editor.allGreen(2)
  await editor.step('find').locator('.preview div').first().click()

  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const picture = viewer.locator('.picture')
  await expect(picture).toHaveAccessibleName(/^3 objects · 320 × 320 px/)
  const [red, green, blue] = ['red 1', 'green 1', 'blue 1'].map((name) => viewer.getByRole('button', { name }))
  if (!red || !green || !blue) throw new Error('A class is missing')
  const [onRed, onGreen] = [await below(RED, red), await below(GREEN, green)]
  await expect.poll(() => pixelsOf(picture, onRed)).toBeGreaterThan(500)
  expect(await pixelsOf(picture, onGreen)).toBeGreaterThan(500)

  await red.click()
  await expect(red).toHaveAttribute('aria-pressed', 'false')
  await expect.poll(() => pixelsOf(picture, RED)).toBeGreaterThan(500)
  expect(await pixelsOf(picture, onRed)).toBeLessThan(20)
  await blue.click({ modifiers: ['Shift'] }) // only this one
  await expect(blue).toHaveAttribute('aria-pressed', 'true')
  await expect.poll(() => pixelsOf(picture, GREEN)).toBeGreaterThan(500)
  await viewer.getByRole('button', { name: 'Show all' }).click()
  await expect.poll(() => pixelsOf(picture, onRed)).toBeGreaterThan(500)
})
