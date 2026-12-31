import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Locator, Page } from '@playwright/test'
import { ROOT } from './server'
import { type Editor, expect, node, RUN, test, wire } from './tools'

// The pictures of the editor in the documentation. They aren't tests, and only `npm run pictures` makes them, after
// `npm run build`. All images in them are samples of the package, so nobody's own pictures get into the documentation.
// Whoever takes a photo of an animal into another picture has to name who has made it (sample.json).

const IMAGES = join(ROOT, 'documentation/images')
const SAMPLES = join(ROOT, 'packages/nodoscope/src/nodoscope/samples')

type Box = { x: number; y: number; width: number; height: number }

/** Of the whole window, or of a part of it. */
async function picture(page: Page, name: string, part?: Locator | Box) {
  await page.mouse.move(0, 0)
  await expect(page.getByRole('tooltip')).toHaveCount(0)
  await page.evaluate(() => Promise.all([...document.images].map((image) => image.decode().catch(() => null))))
  const how = { animations: 'disabled', caret: 'hide' } as const
  const png =
    part && 'x' in part
      ? await page.screenshot({ ...how, clip: part })
      : await (part ?? page).screenshot({ ...how, scale: 'device' })
  const webp = await page.evaluate(async (png) => {
    const image = await createImageBitmap(new Blob([Uint8Array.from(atob(png), (letter) => letter.charCodeAt(0))]))
    const canvas = new OffscreenCanvas(image.width, image.height)
    canvas.getContext('2d')?.drawImage(image, 0, 0)
    const bytes = new Uint8Array(
      await (await canvas.convertToBlob({ type: 'image/webp', quality: 0.86 })).arrayBuffer(),
    )
    return btoa([...bytes].map((byte) => String.fromCharCode(byte)).join(''))
  }, png.toString('base64'))
  writeFileSync(join(IMAGES, `${name}.webp`), Buffer.from(webp, 'base64'))
}

/** The part of the window with all of these, and a little around it. */
async function around(parts: Locator[], margin = 14): Promise<Box> {
  const boxes = await Promise.all(parts.map((part) => part.boundingBox()))
  const found = boxes.filter((box) => box !== null)
  const [x, y] = [Math.min(...found.map((box) => box.x)) - margin, Math.min(...found.map((box) => box.y)) - margin]
  return {
    x,
    y,
    width: Math.max(...found.map((box) => box.x + box.width)) + margin - x,
    height: Math.max(...found.map((box) => box.y + box.height)) + margin - y,
  }
}

/** A message, such as the one after a run, would cover the canvas. */
async function withoutMessages(page: Page, expected = /^(Finished in|This browser draws without)/) {
  const messages = page.getByRole('status')
  await expect(messages.getByText(expected).first()).toBeVisible(RUN)
  await expect(async () => {
    await messages
      .getByRole('button', { name: 'Close', exact: true })
      .first()
      .click({ timeout: 200 })
      .catch(() => null)
    await expect(messages.getByRole('button')).toHaveCount(0, { timeout: 200 })
  }).toPass()
}

/** Draws in the viewer. The points are parts of the image's width and height. */
async function clickOn(viewer: Locator, size: { width: number; height: number }, points: [number, number][]) {
  const box = await viewer.locator('.picture').boundingBox()
  if (!box) throw new Error('There is no picture')
  const scale = Math.min((box.width - 24) / size.width, (box.height - 24) / size.height)
  const left = box.x + (box.width - scale * size.width) / 2
  const top = box.y + (box.height - scale * size.height) / 2
  for (const [x, y] of points) {
    await viewer.page().mouse.click(left + x * scale * size.width, top + y * scale * size.height)
  }
}

/** Opens the viewer on the whole page, ready to draw or to count. */
async function draw(page: Page, button: Locator): Promise<Locator> {
  await button.click()
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const get = viewer.getByRole('button', { name: 'Get the image' })
  await expect(viewer.locator('.picture').or(get)).toBeVisible(RUN)
  if (await get.isVisible()) {
    await get.click()
    await withoutMessages(page, /^Finished in/)
  }
  await viewer.getByRole('button', { name: 'Use the whole window' }).click()
  await expect(viewer.locator('.picture')).toBeVisible(RUN)
  return viewer
}

/** The beginning of the report, as somebody sees it who opens the file. */
async function showReport(editor: Editor, page: Page, height: number): Promise<Page> {
  await editor.step('report').locator('.preview div').first().click()
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const report = await page.request.get((await viewer.locator('iframe').getAttribute('src')) ?? '')
  const paper = await page.context().newPage()
  await paper.setViewportSize({ width: 900, height })
  await paper.setContent(await report.text())
  return paper
}

function workflow(editor: Editor, name: string, content: object): string {
  const path = join(editor.server.work, `${name}.nodoscope.json`)
  writeFileSync(path, JSON.stringify({ nodoscope: 1, name, ...content }))
  return path
}

test('start', async ({ editor, page }) => {
  await editor.open()
  await page.getByText('Use your own images').click()
  await picture(page, 'start', page.getByRole('dialog', { name: 'Welcome to Nodoscope' }))
})

test('nuclei', async ({ editor, page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await editor.open()
  await editor.openTemplate('Count and measure nuclei', 14)
  await editor.button('Run').click()
  await editor.allGreen(14)
  await withoutMessages(page)
  await picture(page, 'editor')

  const paper = await showReport(editor, page, 1000)
  await picture(paper, 'report')
  await paper.close()

  await page.setViewportSize({ width: 1280, height: 760 })
  await page.keyboard.press('v')
  await editor.button('Show the whole workflow').click()
  await editor.step('threshold').locator('.far').dblclick()
  const steps = ['images', 'threshold', 'clean'].map(editor.step)
  await picture(page, 'nodes', await around(steps))

  await editor.step('threshold').focus()
  await page.keyboard.press('i')
  const panel = page.getByRole('region', { name: 'Nodes', exact: true })
  await expect(panel.getByRole('heading', { level: 2 })).toHaveText('Threshold')
  await picture(page, 'what-it-does', { x: 0, y: 0, width: 960, height: 760 })

  await page.keyboard.press('i')
  await page.keyboard.press('/')
  await page.keyboard.type('count')
  await picture(page, 'search', await around([page.getByRole('dialog', { name: 'Add a node' })]))
})

test('guide', async ({ editor, page }) => {
  await editor.open()
  await page.getByText('Use your own images').click()
  await page.getByRole('button', { name: /^Count and measure objects/ }).click()
  const files = page.getByRole('dialog', { name: 'Choose images' })
  await files.getByRole('button', { name: /^Five images of cell nuclei/ }).click()
  await files.getByRole('button', { name: 'images', exact: true }).click()
  await files.getByRole('button', { name: 'Use this folder (5 files)' }).click()
  await expect(page.getByRole('complementary', { name: 'Viewer' })).toContainText('696 × 520 px', RUN)
  await withoutMessages(page)
  await picture(page, 'guide')
})

test('counting', async ({ editor, page }) => {
  const photo = 'elephants-564133.jpg' // "The herd approaches" by ben.hollis, CC BY 2.0. The guide says so too
  const path = workflow(editor, 'Counting', {
    nodes: {
      images: node('load_images', 0, { source: `sample:animals-12/images/${photo}` }),
      by_hand: node('count_by_hand', 320),
    },
    wires: [wire('images.image', 'by_hand.image')],
  })
  await editor.open(path)
  const viewer = await draw(page, editor.step('by_hand').getByRole('button', { name: 'Points: Set points' }))
  // Somebody has marked these animals already, so the points come where they are.
  const { images, annotations } = JSON.parse(readFileSync(join(SAMPLES, 'animals-12/marks.json'), 'utf8'))
  const { id, width, height } = images.find((image: { file_name: string }) => image.file_name.endsWith(photo))
  const boxes: number[][] = annotations
    .filter((mark: { image_id: number }) => mark.image_id === id)
    .map(({ bbox }: { bbox: number[] }) => bbox)
  const points = boxes.map(([x = 0, y = 0, w = 0, h = 0]): [number, number] => [
    (x + w / 2) / width,
    (y + h / 2) / height,
  ])
  await clickOn(viewer, { width, height }, points)
  await picture(page, 'counting')
})

test('compared', async ({ editor, page }) => {
  // With the outlines that people have drawn in the five images, so every number in this picture is real.
  const template = readFileSync(join(SAMPLES, '../templates/count-nuclei.nodoscope.json'), 'utf8')
  const { nodes, wires } = JSON.parse(template)
  const kept = ['images', 'threshold', 'clean', 'split', 'measure', 'summary', 'truth', 'measure_truth']
  const path = workflow(editor, 'Count and measure nuclei', {
    nodes: {
      ...Object.fromEntries(kept.map((id) => [id, nodes[id]])),
      check: node('compare_counts', 1600, { title: 'Nuclei per image' }),
      report: node('report', 1920, { title: 'Nuclei' }),
    },
    wires: [
      ...wires.filter((each: ReturnType<typeof wire>) => kept.includes(String(each.to[0]))),
      wire('summary.table', 'check.found'),
      wire('measure_truth.objects', 'check.manual'),
      ...['summary', 'rows'].map((port) => wire(`check.${port}`, 'report.tables')),
      wire('check.chart', 'report.pictures'),
    ],
  })
  await editor.open(path)
  await editor.button('Run').click()
  await editor.allGreen(10)
  await withoutMessages(page)
  const paper = await showReport(editor, page, 845)
  await picture(paper, 'compared')
  await paper.close()
})

test('plots', async ({ editor, page }) => {
  await editor.open()
  await editor.openTemplate('Measure green cover', 10)
  await editor.button('Run').click()
  await editor.allGreen(10)
  await withoutMessages(page)
  await editor.step('cover').locator('.preview div').first().click()
  await editor.button('Use the whole window').click()
  await picture(page, 'plots')
})

test('drawing', async ({ editor, page }) => {
  const path = workflow(editor, 'Drawing', {
    nodes: {
      map: node('load_images', 0, { source: 'sample:orchard-map/map.tif' }),
      plots: node('draw_regions', 320),
    },
    wires: [wire('map.image', 'plots.image')],
  })
  await editor.open(path)
  const viewer = await draw(page, editor.step('plots').getByRole('button', { name: 'Regions: Draw' }))
  await clickOn(viewer, { width: 2744, height: 2074 }, [
    [0.27, 0.52],
    [0.78, 0.26],
    [0.83, 0.55],
  ])
  await viewer.getByRole('switch', { name: 'Divide into plots' }).click()
  await picture(page, 'drawing')
})

test('wizard', async ({ editor, page }) => {
  // With a real network, which isn't part of the package: uv run --project training python training/export.py dfine-n
  const network = join(ROOT, '.cache/exports/dfine-n/dfine-n.onnx')
  test.skip(!existsSync(network), `There is no ${network}`)
  await page.setViewportSize({ width: 1280, height: 900 })
  await editor.open()
  await page.keyboard.press('Escape')
  const images = join(SAMPLES, 'animals-12/images')
  const first = 'cows-244411.jpg' // "Two Aberdeen Angus Cows" by Simmy's Photography, CC BY 2.0. The guide says so too
  const photos = [first, ...readdirSync(images).filter((name) => name !== first)]
  await editor.drop(editor.canvas, [network, ...photos.map((name) => join(images, name))])
  const wizard = page.getByRole('dialog', { name: 'Add a model' })
  await expect(wizard.getByText(/^Of all usual ways, this one worked best/)).toBeVisible(RUN)
  await expect(wizard.getByRole('img', { name: /objects?$/ })).toBeVisible(RUN)
  await picture(page, 'wizard', wizard)
})

test('models', async ({ editor, page }) => {
  await editor.open()
  await page.keyboard.press('Escape')
  await editor.button('Models').click()
  await picture(page, 'models', page.getByRole('dialog', { name: 'Models' }))
})
