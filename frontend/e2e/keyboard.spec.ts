import type { Locator, Page } from '@playwright/test'
import { expect, makeField, makeSeeds, RUN, test } from './tools'

/** Press Tab until this has the focus, as someone without a mouse does. */
async function tabTo(page: Page, target: Locator, key: 'Tab' | 'Shift+Tab' = 'Tab') {
  for (let i = 0; i < 40; i++) {
    if (await target.evaluate((element) => element === document.activeElement)) return
    await page.keyboard.press(key)
  }
  throw new Error('Tab never got there')
}

/** Every timer comes late, as on a slow computer. The user doesn't wait for it. */
const beBusy = (page: Page) =>
  page.evaluate(() => {
    const [soon, late] = [window.setTimeout, 500]
    window.setTimeout = ((run: () => void, delay = 0) => soon(run, delay + late)) as typeof window.setTimeout
  })

/** The nodes that aren't in sight as a whole. */
const cutOff = (page: Page) =>
  page.evaluate(() => {
    const canvas = document.querySelector('.react-flow')?.getBoundingClientRect()
    return [...document.querySelectorAll<HTMLElement>('.react-flow__node')]
      .filter((node) => {
        const box = node.getBoundingClientRect()
        const beside = !canvas || box.left < canvas.left || box.right > canvas.right
        return beside || box.top < canvas.top || box.bottom > canvas.bottom
      })
      .map((node) => node.dataset.id)
  })

/** What lies over this node: its corners and the middles of its sides. */
const covers = (node: Locator) =>
  node.evaluate((element) => {
    const { left, right, top, bottom } = element.getBoundingClientRect()
    const across = [left + 6, (left + right) / 2, right - 6]
    const places = across.flatMap((x) => [top + 6, (top + bottom) / 2, bottom - 6].map((y) => [x, y] as const))
    const found = places.map(([x, y]) => document.elementFromPoint(x, y)).filter((each) => !element.contains(each))
    return [...new Set(found.map((each) => each?.getAttribute('class') ?? 'nothing'))]
  })

/** How far the middle of the workflow is from the middle of the canvas, in pixels. */
const offCentre = (page: Page) =>
  page.evaluate(() => {
    const boxes = [...document.querySelectorAll('.react-flow__node')].map((node) => node.getBoundingClientRect())
    const canvas = document.querySelector('.react-flow')?.getBoundingClientRect() ?? new DOMRect()
    const [left, right] = [Math.min(...boxes.map((box) => box.left)), Math.max(...boxes.map((box) => box.right))]
    const [top, bottom] = [Math.min(...boxes.map((box) => box.top)), Math.max(...boxes.map((box) => box.bottom))]
    return Math.max(
      Math.abs((left + right) / 2 - (canvas.left + canvas.right) / 2),
      Math.abs((top + bottom) / 2 - (canvas.top + canvas.bottom) / 2),
    )
  })

test('a workflow is made, run and looked at without a mouse', async ({ editor, page }) => {
  const press = async (...keys: string[]) => {
    for (const key of keys) await page.keyboard.press(key)
  }
  const [load, find] = [editor.step('load_images'), editor.step('threshold')]
  await editor.open()
  await expect(page.getByRole('dialog', { name: 'Welcome to Nodoscope' })).toBeVisible()
  await press('Escape')

  await press('/')
  await page.keyboard.type('load im')
  await press('Enter')
  await expect(load).toBeFocused()
  await tabTo(page, load.getByRole('button', { name: 'Choose images' }))
  await press('Enter')
  const files = page.getByRole('dialog', { name: 'Choose images' })
  await tabTo(page, files.getByRole('button', { name: /^Five images of cell nuclei/ }))
  await press('Enter')
  await tabTo(page, files.getByRole('button', { name: 'images', exact: true }))
  await press('Enter')
  await tabTo(page, files.getByRole('button', { name: 'Use this folder (5 files)' }))
  await press('Enter')
  await expect(load).toContainText('Sample: nuclei-5/images')
  await expect(load.getByRole('button', { name: /^Images: / })).toBeFocused() // a dialog gives the focus back

  await press('/')
  await page.keyboard.type('threshold')
  await press('Enter')
  await expect(find).toBeFocused()
  await expect(editor.wires).toHaveCount(1) // it continues from the node that was selected

  // The wire is taken out and put back in with the menu of the node.
  for (const wires of [0, 1]) {
    await press('Shift+F10')
    await page.keyboard.type('connect')
    await press('Enter')
    const output = page.getByRole('menuitemcheckbox', { name: /Load images/ })
    await expect(output).toBeChecked({ checked: wires === 0 })
    await press('Enter')
    await expect(editor.wires).toHaveCount(wires)
    await expect(find).toBeFocused()
  }

  // While a node is selected, the arrow keys move it. After Escape, they go from node to node.
  const place = await find.evaluate((node: HTMLElement) => node.style.transform)
  await press('ArrowDown')
  await expect.poll(() => find.evaluate((node: HTMLElement) => node.style.transform)).not.toBe(place)
  await press('Escape', 'ArrowLeft')
  await expect(load).toBeFocused()
  await press('ArrowRight')
  await expect(find).toBeFocused()
  await press('F2')
  await page.keyboard.type('Dark spots')
  await press('Enter')
  await expect(find).toBeFocused()
  await expect(find).toHaveAccessibleName(/^Dark spots/)

  await press('Control+Enter')
  await editor.allGreen(2)
  await expect(find).toBeFocused()
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  await press('F6')
  await expect(viewer.locator(':focus')).toHaveCount(1)
  await press('Shift+F6')
  await expect(find).toBeFocused() // each part of the window remembers where the focus was

  const selected = page.locator('.react-flow__node.selected')
  await expect(selected).toHaveCount(1)
  await tabTo(page, load, 'Shift+Tab')
  await press('Shift+Enter')
  await expect(selected).toHaveCount(2)
  await press('Shift+Enter')
  await expect(selected).toHaveCount(1)
  await expect(load).toBeFocused()

  // What the keyboard does is meant for the node with the focus. Afterwards it goes on at the nearest one that is left.
  await beBusy(page)
  await press('Delete')
  await expect(editor.steps).toHaveCount(1)
  await press('Delete') // someone holds the key a little too long
  await press('ArrowRight')
  await expect(find).toBeFocused()
})

test('what a node does is one key away, on the canvas, in the list and in the viewer', async ({ editor, page }) => {
  const panel = page.getByRole('region', { name: 'Nodes', exact: true })
  const title = panel.getByRole('heading', { level: 2 })
  await editor.open()
  await editor.openTemplate('Count and measure nuclei', 14)
  const threshold = editor.step('threshold')
  await threshold.focus()
  await page.keyboard.press('i')
  await expect(title).toHaveText('Threshold')
  await expect(panel).toContainText('If some of your images may be empty, set a limit.') // it isn't in the first paragraph
  await expect(threshold).toBeFocused()
  await page.keyboard.press('i')
  await expect(panel).toHaveCount(0)

  // It goes along with the selection, and the name of another node leads to that one.
  await threshold.click({ button: 'right', position: { x: 20, y: 10 } })
  await page.getByRole('menuitem', { name: 'What it does' }).click()
  await expect(title).toHaveText('Threshold')
  await expect(threshold).toBeFocused()
  await editor.step('report').click({ position: { x: 20, y: 10 } })
  await expect(title).toHaveText('Report')
  await panel.getByRole('button', { name: 'Compare areas' }).press('Enter')
  await expect(title).toHaveText('Compare areas')
  await expect(panel.getByRole('region', { name: 'What Compare areas does' })).toBeFocused()

  // The way back leads to its place in the list.
  await page.keyboard.press('i')
  await expect(panel.getByRole('button', { name: 'Compare areas', exact: true })).toBeFocused()
  await page.keyboard.press('i')
  await expect(title).toHaveText('Compare areas')
  await tabTo(page, panel.getByRole('button', { name: 'Add it' }), 'Shift+Tab')
  await page.keyboard.press('Enter')
  await expect(editor.steps).toHaveCount(15)
  await expect(title).toHaveText('Compare areas')

  for (let part = 0; part < 2; part++) await page.keyboard.press('F6') // from the panel to the canvas, then to the viewer
  await expect(page.getByRole('complementary', { name: 'Viewer' }).locator(':focus')).toHaveCount(1)
  await page.keyboard.press('i')
  await expect(title).toHaveText('Load images')

  await page.keyboard.press('/')
  await page.keyboard.type('report')
  const end = page.getByRole('dialog', { name: 'Add a node' }).getByText('Drop one of them on the canvas')
  await expect(end).not.toBeInViewport()
  await expect(async () => {
    await page.keyboard.press('PageDown')
    await expect(end).toBeInViewport({ timeout: 100 })
  }).toPass()
})

test('whoever dictates text can switch off the keys that are only a letter', async ({ editor, page }) => {
  const nodes = page.getByRole('region', { name: 'Nodes', exact: true })
  const help = page.getByRole('dialog', { name: 'Help' })
  const letters = help.getByRole('switch', { name: 'Letters and signs alone are keys too.' })
  await editor.open()
  await page.keyboard.press('Escape')
  await page.keyboard.press('n')
  await expect(nodes).toBeVisible()
  await editor.button('Nodes').hover()
  await expect(page.getByRole('tooltip')).toHaveText('NodesN')
  await page.keyboard.press('?')
  await expect(help.getByText('N', { exact: true })).toBeVisible()
  await tabTo(page, letters)
  await page.keyboard.press('Space')
  await expect(letters).not.toBeChecked()
  await expect(help.getByText('N', { exact: true })).toHaveCount(0)
  await page.keyboard.press('Escape')

  await page.reload()
  await page.keyboard.press('Escape') // the first dialog
  for (const key of ['n', '?', '/']) await page.keyboard.press(key)
  await expect(nodes).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await editor.button('Nodes').hover()
  await expect(page.getByRole('tooltip')).toHaveText('Nodes')
  await editor.button('Help').click()
  await expect(letters).not.toBeChecked()
})

test('someone who types faster than the list of nodes arrives gets the node all the same', async ({ editor, page }) => {
  let arrive = () => {}
  const held = new Promise<void>((resolve) => {
    arrive = resolve
  })
  await page.route('**/api/nodes', async (route) => {
    await held
    await route.continue()
  })
  await editor.open()
  await page.keyboard.press('Escape')
  await page.keyboard.press('/')
  await page.keyboard.type('load im')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog', { name: 'Add a node' })).toContainText('The list of nodes is on its way.')
  arrive()
  await expect(editor.step('load_images')).toBeFocused()
  await expect(editor.steps).toHaveCount(1)
})

test('the whole workflow stays in view, and its names can be read from far away', async ({ editor, page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' }) // the canvas moves softly
  await editor.open()
  await editor.openTemplate('Count and measure nuclei', 14)
  await expect.poll(() => cutOff(page)).toEqual([])
  await editor.button('Nodes').click() // the list takes some of the space
  await expect(page.getByRole('region', { name: 'Nodes' })).toBeVisible()
  await expect.poll(() => cutOff(page)).toEqual([])
  const names = await page.evaluate(() => {
    const zoom = Number(
      document.querySelector<HTMLElement>('.react-flow__viewport')?.style.transform.match(/scale\((.+)\)/)?.[1],
    )
    return [...document.querySelectorAll<HTMLElement>('.far > p')].map((name) => ({
      pixels: Number.parseFloat(getComputedStyle(name).fontSize) * zoom,
      fits:
        name.scrollWidth <= name.clientWidth + 1 &&
        name.getBoundingClientRect().bottom <= (name.closest('.step')?.getBoundingClientRect().bottom ?? 0),
    }))
  })
  expect(names).toHaveLength(14)
  expect(Math.min(...names.map(({ pixels }) => pixels))).toBeGreaterThan(9)
  expect(names.filter(({ fits }) => !fits)).toEqual([])
})

// What a node looks like is known only when the list of all nodes is there. On a slow computer that can be just after the
// workflow has arrived, before the browser has measured anything, or long after it.
for (const [when, delay] of [
  ['before', 600],
  ['after', 0],
] as const) {
  test(`a workflow is in view as a whole if the list of nodes arrives ${when} its nodes are measured`, async ({
    editor,
    page,
  }) => {
    await page.addInitScript((delay) => {
      const Usual = window.ResizeObserver
      window.ResizeObserver = class extends Usual {
        constructor(tell: ResizeObserverCallback) {
          super((sizes, observer) => (delay ? setTimeout(() => tell(sizes, observer), delay) : tell(sizes, observer)))
        }
      }
    }, delay)
    await page.route('**/api/nodes', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 300))
      await route.continue()
    })
    await editor.open(makeField(editor.server.work, 'drawing'))
    await expect(editor.step('plots')).toContainText('Draw regions by hand')
    await page.waitForTimeout(2 * delay + 300)
    expect(await cutOff(page)).toEqual([])
    expect(await offCentre(page)).toBeLessThan(2)
  })
}

test('nothing covers the node that has the focus', async ({ editor, page }) => {
  await editor.open()
  await editor.openTemplate('Count and measure nuclei', 14)
  await page.getByRole('toolbar', { name: 'Canvas' }).getByRole('button', { name: /%$/ }).click() // 100 %
  await page.keyboard.press('F6')
  await expect(page.locator('.react-flow__minimap')).toBeVisible()
  // The small map is in one of the lower corners, and the tools are in the other one.
  for (const name of ['report', 'truth', 'draw', 'images', 'compare']) {
    await editor.step(name).focus()
    await expect.poll(() => covers(editor.step(name)), { message: name }).toEqual([])
  }
})

test('somebody without a mouse opens their own photos and goes on with the guide', async ({ editor, page }) => {
  makeSeeds(editor.server.work)
  const enter = async (target: Locator) => {
    await tabTo(page, target)
    await page.keyboard.press('Enter')
  }
  await editor.open()
  await tabTo(page, page.getByRole('radio', { name: 'Try with sample images' }))
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('radio', { name: 'Use your own images' })).toBeFocused()
  await enter(page.getByRole('button', { name: /^Count and measure objects/ }))
  const files = page.getByRole('dialog', { name: 'Choose images' })
  await enter(files.getByRole('button', { name: 'seeds', exact: true }))
  await enter(files.getByRole('button', { name: 'Use this folder (4 files)' }))
  await expect(editor.step('images')).toBeFocused() // nothing had the focus before the dialog
  await expect(editor.step('images')).toContainText('900 × 600 px', RUN)
  await page.keyboard.press('Shift+F6')
  const guide = page.getByRole('region', { name: 'Guide' })
  await enter(guide.getByRole('button', { name: 'Threshold' }).first())
  await expect(editor.step('threshold')).toBeFocused()
})
