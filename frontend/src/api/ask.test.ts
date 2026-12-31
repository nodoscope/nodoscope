import { beforeEach, expect, test, vi } from 'vitest'

/** What the server got, as pairs of a route and a body. */
const got: [string, unknown][] = []
let works = true

/** A page that was loaded just now, because it counts what it has said. */
async function page() {
  vi.resetModules()
  return import('./ask')
}

beforeEach(() => {
  got.length = 0
  works = true
  vi.stubGlobal('fetch', (path: string, { body }: { body: string }) => {
    got.push([path, JSON.parse(body)])
    return works
      ? Promise.resolve(new Response(null, { status: 204 }))
      : Promise.reject(new TypeError('Failed to fetch'))
  })
})

const told = () => got.map(([, body]) => (body as { text: string }).text.split('\n')[0])

test('mistakes of the page reach the log, each once and with the parts that it happened in', async () => {
  const { confess } = await page()
  const mistake = new TypeError('x is null')
  await confess(mistake, '\n    at Visual\n    at Safe\n    at div\n    at aside\n    at a\n    at b\n    at App')
  await confess(mistake, '\n    at Visual\n    at Safe\n    at div\n    at aside\n    at a\n    at b\n    at App')
  expect(got).toHaveLength(1)
  const [[path, body]] = got as [[string, { text: string }]]
  expect(path).toBe('/api/page-problem')
  expect(body.text).toMatch(/^TypeError: x is null\n/)
  expect(body.text).toContain('at Visual\n')
  expect(body.text).not.toContain('at App')
})

test('a page that breaks again and again says so only for a while', async () => {
  const { confess } = await page()
  for (let n = 0; n < 50; n++) await confess(`number ${n}`)
  expect(told()).toHaveLength(20)
})

test('what nobody waits for any more is no mistake, and a server that is gone makes no new one', async () => {
  const { confess } = await page()
  await confess(new DOMException('The user aborted a request.', 'AbortError'))
  expect(got).toEqual([])
  works = false
  await expect(confess('something else')).resolves.toBeUndefined()
})

test('an answer of the server is for the user, and everything else is our mistake', async () => {
  const { explain, Refused } = await page()
  const refused = new Refused({ message: 'The disk is full.', hint: 'Free some space.', code: 'full' })
  expect(explain(refused)).toBe(refused)
  expect(got).toEqual([])
  expect(explain(new RangeError('Invalid array length')).code).toBe('broken')
  expect(told()).toEqual(['RangeError: Invalid array length'])
})
