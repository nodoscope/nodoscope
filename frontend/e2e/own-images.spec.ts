import { expect, makeSeeds, RUN, test } from './tools'

const NODES = 16

test('somebody counts things in their own photos, and hears what is wrong and where to change it', async ({
  editor,
  page,
}) => {
  makeSeeds(editor.server.work)
  await editor.open()
  await page.getByText('Use your own images').click()
  await page.getByRole('button', { name: /^Count and measure objects/ }).click()

  const files = page.getByRole('dialog', { name: 'Choose images' })
  await files.getByRole('button', { name: 'slides', exact: true }).click()
  await expect(files).toContainText("3 other files can't be used here.")
  await expect(files).toContainText('Save the images as TIFF')
  await files.getByRole('navigation').getByRole('button').first().click()
  await files.getByRole('button', { name: 'seeds', exact: true }).click()
  await files.getByRole('button', { name: 'Use this folder (4 files)' }).click()

  // The first photo is there at once. Nobody has asked for a run, so nobody hears of one.
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await expect(viewer.getByRole('button', { name: /^IMG_1 1 of 4$/ })).toBeVisible(RUN)
  await expect(viewer).toContainText('900 × 600 px')
  await expect(editor.lit('done', 'cached')).toHaveCount(1)
  await expect(page.getByText(/^Finished in/)).toHaveCount(0)

  // Nothing else is known yet about these photos: are the things in them brighter or darker?
  await editor.button('Run').click()
  await expect(page.getByText(/^Finished in .* Count by hand waits for you\.$/)).toBeVisible(RUN)
  await expect(page.getByText('Threshold has a warning.')).toBeVisible()
  await expect(viewer).toContainText('Threshold: One object covers more than half of the image.')
  await viewer.getByRole('button', { name: /^IMG_1/ }).click()
  await expect(page.getByRole('checkbox', { name: 'only the 4 with a warning' })).toBeVisible()
  await page.keyboard.press('Escape')
  await viewer.getByRole('button', { name: 'Go to this node' }).click()
  const threshold = editor.step('threshold')
  await expect(threshold).toBeFocused()
  await expect(threshold.getByRole('img', { name: 'Done, with a warning' })).toBeVisible()
  await threshold.getByRole('combobox', { name: 'Objects' }).selectOption('Darker')
  await editor.button('Run').click()
  await expect(viewer.getByRole('button', { name: 'Go to this node' })).toHaveCount(0, RUN)
  await expect(threshold.getByRole('img', { name: /^Done/ })).toBeVisible(RUN)
  await expect(viewer).toContainText('12 objects')
  await editor.button('Next image').click()
  await expect(viewer).toContainText('15 objects')

  // The panel beside the canvas says what to do next, and its links lead there.
  const guide = page.getByRole('region', { name: 'Guide' })
  await guide.getByRole('button', { name: 'Count by hand' }).click()
  await expect(editor.step('by_hand')).toBeFocused()
  await expect(editor.step('by_hand').getByRole('button', { name: 'Points: Set points' })).toBeInViewport()
})

test('whoever puts their own photos into the workflow with samples can go on in the other one', async ({
  editor,
  page,
}) => {
  const photos = makeSeeds(editor.server.work)
  await editor.open()
  await editor.openTemplate('Count and measure nuclei', 14)
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await editor.button('Run').click()
  await editor.allGreen(14)
  await viewer.getByRole('button', { name: 'Next image' }).click()

  // The outlines that belong to the samples know these images only. The user wants to see the new ones.
  await editor.drop(editor.step('images'), photos)
  await expect(viewer.getByRole('button', { name: /^IMG_1 1 of 4$/ })).toBeVisible(RUN)
  await page.getByRole('alert').getByRole('button', { name: 'Open that version' }).click()
  await expect(editor.steps).toHaveCount(NODES)
  await expect(page.getByRole('dialog')).toHaveCount(0) // nobody has to choose the photos again
  await expect(page.getByRole('region', { name: 'Guide' })).toContainText('Count and measure objects')
  await expect(editor.step('images').getByRole('button', { name: 'Images: 4 files' })).toBeVisible()
  await expect(viewer.getByRole('button', { name: /^IMG_1 .*1 of 4$/ })).toBeVisible(RUN)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page.getByRole('button', { name: 'Bring it back' }).click()
  await expect(editor.steps).toHaveCount(14)
})
