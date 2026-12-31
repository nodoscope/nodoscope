import type { Browser, Page } from '@playwright/test'
import { Editor, expect, node, SAMPLE, test, wire } from './tools'

// The page and AI assistants: how to connect one, and what `open_editor` does, one of their tools. It opens a page in the
// browser of the user.

/** As an assistant opens it: in a browser that has never been here, with an invitation instead of the key. */
async function opened(browser: Browser, page: Page, asked: Record<string, string>): Promise<Page> {
  const { key } = await (await page.request.post('/api/invitations')).json()
  const context = await browser.newContext({ baseURL: new URL(page.url()).origin })
  const other = await context.newPage()
  await other.goto(`/?${new URLSearchParams({ key, ...asked })}`)
  await expect.poll(() => new URL(other.url()).search).toBe('') // nothing of it stays in the history
  return other
}

test('an assistant shows the user a workflow that it has written, and later its results', async ({
  browser,
  editor,
  page,
  server,
}) => {
  await editor.open()
  const workflow = {
    nodoscope: 1,
    name: 'Bright spots',
    nodes: {
      images: node('load_images', 0, { source: SAMPLE }),
      find: node('threshold', 0, { adjust: 0.9 }),
      measure: node('measure_objects', 0),
      counts: node('summarise', 0),
    },
    wires: [
      wire('images.image', 'find.image'),
      wire('find.labels', 'measure.labels'),
      wire('measure.objects', 'counts.objects'),
    ],
  }
  const handover = { opened: { workflow, path: null, folder: null }, unsaved: true }
  const answer = await page.request.post('/api/handovers', { data: handover })

  const user = new Editor(await opened(browser, page, { handover: await answer.json() }), server)
  await expect(user.steps).toHaveCount(4)
  await expect(user.step('find').getByRole('textbox', { name: 'Adjust' })).toHaveValue('0.9')
  await expect(user.page.getByLabel('Name of the workflow')).toHaveValue('Bright spots')
  await expect(user.page.getByRole('img', { name: "Has changes that aren't saved" })).toBeVisible()
  const places = await user.steps.evaluateAll((steps) => steps.map((step) => (step as HTMLElement).style.transform))
  expect(new Set(places).size).toBe(4) // nobody has said where they should stand
  await user.button('Run').click()
  await user.allGreen(4)

  const [run, ...others] = (await editor.runs()) as { id: string }[]
  expect(others).toEqual([])
  const later = new Editor(await opened(browser, page, { run: run?.id ?? '' }), server)
  await later.allGreen(4)
  await expect(later.step('counts').getByRole('cell', { name: 'D06_s8' })).toBeVisible()
  expect(await editor.runs()).toHaveLength(1) // it shows the results, and doesn't make them again
})

test('a page for a workflow that is gone says so, and offers the templates', async ({ browser, editor, page }) => {
  await editor.open()
  const other = await opened(browser, page, { handover: 'nothing' })
  await expect(other.getByText("This workflow isn't in memory any more.")).toBeVisible()
  await expect(other.getByRole('dialog', { name: 'Welcome to Nodoscope' })).toBeVisible()
})

test('the user reads how to connect an assistant, and copies the line for it', async ({ context, editor, page }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await editor.open()
  await page.getByRole('dialog', { name: 'Welcome to Nodoscope' }).getByRole('button', { name: 'Close' }).click()
  await editor.button('File and settings').click()
  await page.getByRole('menuitem', { name: 'Connect an AI assistant…' }).click()
  const dialog = page.getByRole('dialog', { name: 'Connect an AI assistant' })
  const program = (name: string) => dialog.getByRole('radio', { name, exact: true })
  await expect(program('Claude Code')).toBeFocused()
  await expect(dialog.locator('pre')).toContainText(/^claude mcp add .* ("--"|--) .*nodoscope mcp$/)
  await page.keyboard.press('ArrowRight')
  await expect(program('Codex')).toBeChecked()
  await dialog.getByRole('button', { name: 'Copy' }).click()
  await expect(dialog.getByText('Copied.')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(/^codex mcp add nodoscope /)

  // The label takes the click, because the button of the browser itself is hidden.
  await dialog.getByText('LM Studio', { exact: true }).click()
  const server = JSON.parse(await dialog.locator('pre').innerText()).mcpServers.nodoscope
  expect(server.args.at(-1)).toBe('mcp')
  const link = new URL((await dialog.getByRole('link', { name: 'Add to LM Studio' }).getAttribute('href')) ?? '')
  expect(JSON.parse(atob(link.searchParams.get('config') ?? ''))).toEqual(server)
})
