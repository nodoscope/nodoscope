import type { Page } from '@playwright/test'
import { expect, test } from './tools'

// scripts/website.py makes the manual. Run it before these tests.

/** The page that a link opens, and what the browser says about it. */
async function follow(page: Page, link: string | RegExp) {
  const said: string[] = []
  const opened = page.context().waitForEvent('page')
  await page.getByRole('link', { name: link }).click()
  const manual = await opened
  manual.on('console', (message) => {
    if (message.type() === 'error' || message.type() === 'warning') said.push(message.text())
  })
  manual.on('pageerror', (error) => said.push(error.message))
  await manual.waitForURL('**/manual/**') // until it is there as a whole. A new tab can't be loaded again before
  return { manual, said }
}

test('the manual opens from the help, and its search works under strict rules', async ({ editor, page }) => {
  await editor.open()
  await page.keyboard.press('Escape')
  await page.keyboard.press('F1')
  await expect(page.getByRole('dialog', { name: 'Help' })).toBeVisible()
  const { manual, said } = await follow(page, /^Open the manual/)
  await manual.reload() // what it said before we listened
  await expect(manual.getByRole('heading', { level: 1 })).toHaveText(/^Counts and sizes from your images/)
  await manual.getByRole('button', { name: /^Search/ }).click()
  await manual.getByRole('combobox', { name: 'Search' }).fill('narrower by')
  await manual.getByRole('option', { name: 'Settings' }).click()
  await expect(manual).toHaveURL(/\/manual\/nodes\/split-objects\//)
  await expect(manual.getByRole('heading', { level: 1 })).toHaveText(/^Split touching objects/)
  expect(said).toEqual([])

  const asked = manual.evaluate(() => fetch('/api/nodes').then(({ status }) => status))
  await expect(asked).rejects.toThrow() // its scripts can't use what the user may
})

test('a node, a template and the wizard lead to their pages', async ({ editor, page }) => {
  await editor.open()
  await page.getByText('Use your own images').click()
  const template = await follow(page, /^What you need.*Count and measure objects/)
  await expect(template.manual.getByRole('heading', { level: 1 })).toHaveText(/^Count and measure objects/)
  await template.manual.close()
  await editor.openTemplate('Count and measure objects', 16)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('region', { name: 'Guide' }).getByRole('link', { name: /^What you need/ })).toBeVisible()

  await editor.button('Nodes').click()
  await editor.button('What Threshold does').click()
  const node = await follow(page, /^More about it in the manual/)
  await expect(node.manual.getByRole('heading', { level: 1 })).toHaveText(/^Threshold/)
  await node.manual.close()

  await editor.button('Models').click()
  await page.getByRole('button', { name: 'Add your own…' }).click()
  const model = await follow(page, /^How to get such a file/)
  await expect(model.manual.getByRole('heading', { name: /^Add your own/ })).toBeInViewport()
})

test('without a manual, nothing leads there', async ({ editor, page }) => {
  await page.route('**/api/nodes', async (route) => {
    const answer = await route.fetch()
    await route.fulfill({ response: answer, json: { ...(await answer.json()), manual: {} } })
  })
  await editor.open()
  await page.getByText('Use your own images').click()
  await expect(page.getByRole('button', { name: /^Count and measure objects/ })).toBeVisible()
  const links = page.locator('a[href^="/manual/"]')
  await expect(links).toHaveCount(0)
  await page.keyboard.press('Escape')
  await editor.button('Help').click()
  await expect(page.getByRole('dialog', { name: 'Help' })).toContainText('Keyboard and mouse')
  await expect(links).toHaveCount(0)
})
