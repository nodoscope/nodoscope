import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, makeFlight, node, RUN, test, wire } from './tools'

test('photos that show the same ground are left out, and nobody counts on them', async ({ editor, page }) => {
  const file = join(editor.server.work, 'flight.nodoscope.json')
  const nodes = {
    images: node('load_images', 0, { source: makeFlight(editor.server.work) }),
    scale: node('scale_from_height', 320),
    apart: node('leave_out_overlap', 640),
    hand: node('count_by_hand', 960),
  }
  const wires = [
    wire('images.image', 'scale.image'),
    wire('scale.image', 'apart.photos'),
    wire('apart.image', 'hand.image'),
  ]
  writeFileSync(file, JSON.stringify({ nodoscope: 1, name: 'Flight', nodes, wires }))
  await editor.open(file)
  await editor.button('Run').click()
  await expect(editor.lit('done', 'cached')).toHaveCount(3, RUN)

  // The user goes through those that are left.
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const list = viewer.getByRole('button', { name: /^DJI_/ })
  await expect(list).toHaveText('DJI_00001 of 3')
  await expect(viewer).toContainText('3 of 5 photos are left.')
  await editor.button('Next image').click()
  await expect(list).toHaveText('DJI_00022 of 3')

  // All of them are still there for whoever looks at the photos themselves.
  const goTo = async (name: string) => {
    await viewer.locator('header').getByRole('button').first().click()
    await page.getByRole('menuitem', { name }).click()
  }
  await goTo('Load images')
  await expect(list).toHaveText('DJI_00023 of 5')
  await editor.button('Next image').click()
  await expect(list).toHaveText('DJI_00034 of 5')
  await expect(editor.step('apart')).toContainText('Nothing for this image')
  await goTo('Leave out overlapping photos')
  await expect(list).toHaveText('DJI_00033 others')
  await expect(viewer).toContainText('This node has nothing for this image.')
  await viewer.getByRole('button', { name: 'Go to its first image' }).click()
  await expect(list).toHaveText('DJI_00001 of 3')

  // Points on two of the three. None of them is on a photo that isn't there any more.
  await goTo('Count by hand')
  await viewer.getByRole('button', { name: 'Set points' }).first().click()
  const picture = viewer.locator('.picture')
  await picture.click({ position: { x: 60, y: 60 } })
  await expect(viewer).toContainText('You have counted on 1 of 3 images.')
  await editor.button('Next image').click()
  await expect(list).toHaveText('DJI_00022 of 3')
  await picture.click({ position: { x: 80, y: 60 } })
  await expect(viewer).toContainText('You have counted on 2 of 3 images.')
  await expect(viewer.getByText(/^Not shown/)).toHaveCount(0)
  await viewer.getByRole('button', { name: 'Done' }).click()
  await editor.button('Run').click()
  await editor.allGreen(4)
})
