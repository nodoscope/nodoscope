import type { Locator } from '@playwright/test'
import { type Editor, expect, test } from './tools'

const TEMPLATE = 'Count and measure nuclei'
const NODES = 14

async function results(editor: Editor) {
  await editor.open()
  await editor.openTemplate(TEMPLATE, NODES)
  await editor.button('Run').click()
  await editor.allGreen(NODES)
  const viewer = editor.page.getByRole('complementary', { name: 'Viewer' })
  const picture = viewer.locator('.picture')
  const place = async () => {
    const box = await picture.boundingBox()
    if (!box) throw new Error('There is no picture')
    return box
  }
  const middle = async () => {
    const { x, y, width, height } = await place()
    return { x: x + width / 2, y: y + height / 2 }
  }
  /** Moves the pointer over the picture until this note says what is below it. */
  const find = async (note: Locator) => {
    const { x, y, width, height } = await place()
    const STEP = 45 // pixels. An object that was chosen in the table is larger
    for (let time = 0; time < 5; time++) {
      for (let down = STEP / 2; down < height; down += STEP) {
        for (let across = STEP / 2; across < width; across += STEP) {
          await editor.page.mouse.move(x + across, y + down)
          if (await note.isVisible()) return { x: x + across, y: y + down }
        }
      }
    }
    throw new Error('The pointer never found it')
  }
  return { viewer, picture, middle, find, chosen: viewer.locator('tr[aria-current]') }
}

test('an object that is chosen in the table is chosen in the picture, and the other way round', async ({
  editor,
  page,
}) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' }) // the picture moves softly
  const { viewer, picture, find, chosen } = await results(editor)
  await expect(picture).toHaveAccessibleName(/^\d+ objects · 696 × 520 px · /)
  await expect(viewer.getByRole('button', { name: /^matched \d+$/ })).toHaveAttribute('aria-pressed', 'true')

  const byArea = viewer.getByRole('button', { name: 'Area' })
  await byArea.click() // the largest one comes first
  await byArea.click() // the smallest one, which is too small to be seen well, so the picture goes there
  await expect(viewer.getByRole('group', { name: 'Table of all objects' })).toHaveAttribute('aria-busy', 'false')
  await viewer.locator('tbody tr').first().click()
  await expect(chosen).toHaveCount(1)
  const number = await chosen.getByRole('cell').first().textContent()
  const note = picture.getByText(new RegExp(`^Object ${number} · `))
  const { x, y } = await find(note)

  await byArea.click() // the order from the beginning, in which it is somewhere else
  await expect(chosen).toHaveCount(0)
  await page.mouse.click(x, y)
  await expect(chosen).toBeInViewport()
  await expect(chosen.getByRole('cell').first()).toHaveText(number ?? '')

  const group = (await note.textContent())?.split(' · ')[1] ?? ''
  await viewer.getByRole('button', { name: new RegExp(`^${group} `) }).click()
  await page.mouse.move(x + 1, y)
  await expect(note).toHaveCount(0) // what is hidden can't be pointed at
})

test('the viewer goes from image to image, and shows tables and files too', async ({ editor, page }) => {
  const { viewer, picture, middle } = await results(editor)
  const image = viewer.getByRole('button', { name: /\d of 5$/ })
  const [first, name] = [await image.textContent(), await picture.getAttribute('aria-label')]
  await viewer.getByRole('button', { name: 'Next image' }).click()
  await expect(image).not.toHaveText(first ?? '')
  await expect(picture).not.toHaveAccessibleName(name ?? '')

  await page.keyboard.press('m')
  const { x, y } = await middle()
  await page.mouse.click(x - 100, y)
  await page.mouse.click(x + 100, y)
  await expect(picture.getByText(/^\d+(\.\d+)? µm$/).last()).toBeVisible() // the workflow knows the size of a pixel
  await page.keyboard.press('m')

  await editor.step('summary').locator('.preview div').first().click()
  const rows = viewer.locator('tbody tr')
  await expect(rows).toHaveCount(5)
  await rows.filter({ hasText: 'D06_s8' }).click()
  await expect(image).toContainText('D06_s8')
  await expect(rows.filter({ hasText: 'D06_s8' })).toHaveAttribute('aria-current', 'true')

  await editor.step('save_counts').locator('.preview div').first().click()
  await expect(viewer.getByRole('link', { name: 'Download' })).toBeVisible()
  await expect(
    viewer
      .getByRole('group', { name: /\.xlsx$/ })
      .locator('tbody tr')
      .first(),
  ).toContainText('_s')
})
