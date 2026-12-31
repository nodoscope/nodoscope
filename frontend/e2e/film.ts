import { execFileSync } from 'node:child_process'
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { CDPSession, Locator, Page } from '@playwright/test'
import { ROOT } from './server'
import { type Editor, expect, RUN, test } from './tools'

// The film in the README, and the picture that other sites show beside a link to Nodoscope. They aren't tests, and only
// `npm run film` makes them, after `npm run build`. It is the real editor with samples of the package, as fast as it is on
// this computer. The pictures go to .cache/film, and scripts/film.py joins them.

const FOLDER = join(ROOT, '.cache/film')
const IMAGES = join(ROOT, '.github/images')
const SIZE = { width: 1120, height: 630 } // A README is less wide, so nothing in it may be small.
const STRIP = 58 // pixels below the editor, where a sentence says what happens

/** Something that is there from this time on, in seconds since the scene has begun. */
type Moment = { at: number; file: string }
type Scene = { frames: Moment[]; texts: Moment[]; seconds: number }
type Hand = { move: (x: number, y: number) => void; press: () => void; hold: (file: string) => void }

/** Keeps what the browser draws, and when. */
class Camera {
  private readonly page: Page
  private readonly scenes: Scene[] = []
  private readonly texts: string[] = []
  private client: CDPSession | undefined
  private began = 0
  private count = 0
  private at = { x: 640, y: 300 }

  constructor(page: Page) {
    this.page = page
  }

  private now = () => Date.now() / 1000 - this.began

  /** From now on, until cut(). Whatever happens between two scenes isn't in the film. */
  async roll(text: string, from = this.at) {
    const frames: Moment[] = []
    this.scenes.push({ frames, texts: [], seconds: 0 })
    await this.moveTo(from.x, from.y)
    this.client = await this.page.context().newCDPSession(this.page)
    this.client.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
      this.count += 1
      const file = `${String(this.count).padStart(5, '0')}.png`
      writeFileSync(join(FOLDER, file), Buffer.from(data, 'base64'))
      frames.push({ at: Math.max(0, (metadata.timestamp ?? 0) - this.began), file })
      this.client?.send('Page.screencastFrameAck', { sessionId }).catch(() => null)
    })
    this.began = Date.now() / 1000
    await this.client.send('Page.startScreencast', { format: 'png' })
    this.say(text)
  }

  async cut() {
    const scene = this.scenes.at(-1)
    if (scene) scene.seconds = this.now()
    await this.client?.send('Page.stopScreencast')
    await this.client?.detach()
    this.client = undefined
  }

  /** A sentence below the editor. */
  say(text: string) {
    const texts = this.scenes.at(-1)?.texts ?? []
    this.texts.push(text)
    texts.push({ at: texts.length ? this.now() : 0, file: `text-${this.texts.length}.png` })
  }

  wait = (seconds: number) => this.page.waitForTimeout(1000 * seconds)

  private async moveTo(x: number, y: number) {
    this.at = { x, y }
    await this.page.mouse.move(x, y)
    await this.page.evaluate(([x, y]) => window.hand.move(x, y), [x, y] as const)
  }

  /** Does this again and again with the part that is done, from 0 to 1. It starts and stops slowly, as a hand does. */
  private async during(seconds: number, step: (share: number) => Promise<void>) {
    const began = performance.now()
    for (let share = 0; share < 1; ) {
      share = Math.min(1, (performance.now() - began) / 1000 / seconds)
      await step(share < 0.5 ? 2 * share * share : 1 - (2 - 2 * share) ** 2 / 2)
      await this.wait(0.01)
    }
  }

  async glide(x: number, y: number, seconds = 0.7) {
    const from = this.at
    await this.during(seconds, (share) => this.moveTo(from.x + share * (x - from.x), from.y + share * (y - from.y)))
  }

  async goTo(target: Locator, seconds?: number, [across, down] = [0.5, 0.5]) {
    const box = await target.boundingBox()
    if (!box) throw new Error(`${target} isn't on the page`)
    await this.glide(box.x + across * box.width, box.y + down * box.height, seconds)
  }

  async click(target: Locator, seconds?: number, place?: [number, number]) {
    await this.goTo(target, seconds, place)
    await this.wait(0.15)
    await this.page.evaluate(() => window.hand.press())
    await this.page.mouse.down()
    await this.wait(0.08)
    await this.page.mouse.up()
  }

  /** Takes the knob of a slider from one value to another one. */
  async slide(slider: Locator, from: number, to: number, seconds: number) {
    const box = await slider.boundingBox()
    if (!box) throw new Error(`${slider} isn't on the page`)
    const least = Number(await slider.getAttribute('min'))
    const most = Number(await slider.getAttribute('max'))
    const knob = box.height
    const place = (value: number) => box.x + knob / 2 + ((value - least) / (most - least)) * (box.width - knob)
    await this.glide(place(from), box.y + box.height / 2)
    await this.wait(0.15)
    await this.page.evaluate(() => window.hand.press())
    await this.page.mouse.down()
    await this.glide(place(to), box.y + box.height / 2, seconds)
    await this.page.mouse.up()
  }

  async scroll(down: number, seconds: number) {
    let done = 0
    await this.during(seconds, async (share) => {
      await this.page.mouse.wheel(0, share * down - done)
      done = share * down
    })
  }

  async finish() {
    const paper = await this.page.context().newPage()
    await paper.setViewportSize({ width: SIZE.width, height: STRIP })
    for (const [number, text] of this.texts.entries()) {
      await paper.setContent(
        `<body style="margin:0;height:100vh;display:grid;place-items:center;background:#0f766e;color:#fff;font:600 25px 'Segoe UI',system-ui">${text}`,
      )
      await paper.screenshot({ path: join(FOLDER, `text-${number + 1}.png`) })
    }
    writeFileSync(join(FOLDER, 'film.json'), JSON.stringify({ scenes: this.scenes }, null, 1))
  }
}

declare global {
  interface Window {
    hand: Hand
  }
}

/** The browser draws no pointer into its pictures. This one goes where the camera says, above everything else. */
function drawHand() {
  if (window !== window.parent) return
  // Nobody has to read here that this browser draws without a graphics chip.
  localStorage.setItem('nodoscope.slow', 'yes')
  const hand = document.createElement('div')
  const bare = { inset: '0 auto auto 0', margin: '-3px 0 0 -5px', padding: '0', border: '0', background: 'none' }
  Object.assign(hand.style, { ...bare, overflow: 'visible', pointerEvents: 'none' })
  hand.popover = 'manual' // so it can be above dialogs
  hand.ariaHidden = 'true'
  hand.innerHTML =
    '<svg width="32" height="32" viewBox="0 0 24 24"><path d="M4 2v17.5l4.6-4.2 3 6.7 3.1-1.4-3-6.5h6.2z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg><b></b>'
  const file = hand.querySelector('b')
  window.hand = {
    move(x, y) {
      hand.style.transform = `translate(${x}px, ${y}px)`
      if (!hand.isConnected) document.body.append(hand)
      hand.hidePopover() // What has been shown last is above the rest.
      hand.showPopover()
    },
    press() {
      const ring = document.createElement('i')
      const place = { position: 'absolute', left: '-19px', top: '-21px', width: '48px', height: '48px' }
      Object.assign(ring.style, { ...place, boxSizing: 'border-box', borderRadius: '50%', border: '4px solid #0f766e' })
      hand.append(ring)
      const grow = [
        { transform: 'scale(0.3)', opacity: 1 },
        { transform: 'scale(1)', opacity: 0 },
      ]
      ring.animate(grow, { duration: 450, easing: 'ease-out' }).onfinish = () => ring.remove()
    },
    hold(name) {
      if (!file) return
      file.textContent = name
      file.style.cssText = name
        ? 'position:absolute;left:30px;top:26px;padding:8px 14px;border-radius:6px;background:#fff;color:#111;border:2px solid #0f766e;font:600 17px system-ui;white-space:nowrap;box-shadow:0 4px 12px #0004'
        : ''
    },
  }
}

/** Messages, such as the one after a run, would cover the canvas. */
async function closeMessages(page: Page) {
  const close = page.getByRole('status').getByRole('button', { name: 'Close', exact: true })
  while (await close.count()) {
    await close
      .first()
      .click({ timeout: 300 })
      .catch(() => null)
  }
}

/** Opens the editor as on the first day, with only this beside the canvas. */
async function begin({ page, editor }: { page: Page; editor: Editor }, screen = {}) {
  const beside = JSON.stringify({ theme: 'light', panel: null, minimap: false, viewer: false, ...screen })
  await page.addInitScript((beside) => {
    if (window !== window.parent) return // a report has no storage
    sessionStorage.clear() // so no workflow is still open
    localStorage.setItem('nodoscope.screen', beside)
  }, beside)
  await editor.open()
  const pictures = page.getByRole('dialog').locator('img')
  await expect(pictures).not.toHaveCount(0)
  await pictures.evaluateAll((images) => Promise.all(images.map((image) => (image as HTMLImageElement).decode())))
}

test.use({
  viewport: SIZE,
  deviceScaleFactor: 1,
  contextOptions: { reducedMotion: 'no-preference' },
  // With the graphics chip, as in the browser of whoever sees the film. Tests do without it.
  launchOptions: { args: process.platform === 'win32' ? ['--use-angle=d3d11'] : ['--enable-gpu'] },
})

test('film', async ({ editor, page }) => {
  rmSync(FOLDER, { recursive: true, force: true })
  for (const folder of [FOLDER, IMAGES]) mkdirSync(folder, { recursive: true })
  await page.addInitScript(drawHand)
  const camera = new Camera(page)
  const viewer = page.getByRole('complementary', { name: 'Viewer' })
  const watch = (id: string) => editor.step(id).locator('.preview > div').first()

  // The first run also loads libraries. So something else runs before.
  await begin({ page, editor })
  await editor.openTemplate('Measure green cover', 10)
  await editor.button('Run').click()
  await editor.allGreen(10)

  await begin({ page, editor })
  await camera.wait(0.5)
  await camera.roll('Choose a workflow, and press Run.')
  await camera.wait(0.5)
  await camera.click(page.getByRole('button', { name: /^Count trees on a map/ }), 0.7, [0.4, 0.5])
  await expect(editor.steps).toHaveCount(17)
  await camera.wait(0.6)
  await camera.click(editor.button('Run'))
  await expect(editor.lit('done', 'cached')).toHaveCount(15, RUN) // two wait for somebody who counts by hand
  camera.say('423 trees on a map from a drone, and how many in each block.')
  await camera.wait(0.3)
  await camera.click(watch('count'))
  await expect(viewer.getByRole('row').nth(3)).toBeVisible(RUN)
  await camera.wait(0.5)
  await camera.click(viewer.getByRole('button', { name: 'Use the whole window' }))
  await camera.wait(0.8)
  await camera.goTo(viewer.locator('.picture').getByText('Block 4', { exact: true }), 0.7, [0.5, 1.8])
  await camera.scroll(-640, 1.2)
  await camera.wait(1.5)
  await camera.cut()

  await begin({ page, editor }, { viewer: true, viewerWidth: 520, viewerShare: 0.8 })
  await editor.openTemplate('Count and measure nuclei', 14)
  await editor.step('threshold').locator('.far').dblclick()
  const adjust = editor.step('threshold').getByRole('textbox', { name: 'Adjust' })
  await adjust.fill('1.5')
  await adjust.press('Enter')
  await editor.button('Run').click()
  await editor.allGreen(14)
  await editor.button('Show the whole workflow').click()
  await watch('compare').click()
  await editor.step('threshold').locator('.far').dblclick()
  await closeMessages(page)
  await camera.wait(0.5)
  await camera.roll('Yellow nuclei were missed. Change a setting, and try it on one image.')
  await camera.wait(1)
  await camera.slide(editor.step('threshold').getByRole('slider', { name: 'Adjust' }), 1.5, 0.85, 0.9)
  await expect(adjust).toHaveValue('0.85')
  await camera.click(editor.button('Try on this image'))
  await expect(viewer).toContainText(/matched\s*151/, RUN)
  await camera.wait(1.6)
  await camera.cut()

  await editor.button('Run').click()
  await editor.allGreen(14)
  await editor.button('Show the whole workflow').click()
  await closeMessages(page)
  await camera.wait(0.5)
  await camera.roll('The report says how good the count is, and how it was made.')
  await camera.click(watch('report'))
  await camera.wait(0.4)
  await camera.click(viewer.getByRole('button', { name: 'Use the whole window' }))
  await camera.goTo(viewer.locator('iframe'), 0.6, [0.85, 0.5])
  await camera.wait(1)
  await camera.scroll(900, 1.4)
  await camera.wait(0.8)
  await camera.cut()

  await viewer.getByRole('combobox', { name: 'Which of its results' }).selectOption('PDF')
  const waiting = page.waitForEvent('download')
  await viewer.getByRole('link', { name: 'Download' }).click()
  const report = join(FOLDER, 'report.pdf')
  await (await waiting).saveAs(report)
  await begin({ page, editor })
  await page.getByRole('button', { name: /^Empty canvas/ }).click()
  await expect(editor.steps).toHaveCount(0)
  await camera.wait(0.5)
  await camera.roll('Whoever gets the report drops it on the canvas, and has the whole workflow.', { x: 120, y: 600 })
  await page.evaluate(() => window.hand.hold('report.pdf'))
  await editor.drop(editor.canvas, [report], () => camera.glide(560, 280, 1.4))
  await page.evaluate(() => window.hand.hold(''))
  await expect(editor.steps).toHaveCount(14)
  await camera.wait(1.2)
  await camera.cut()

  await camera.finish()
  const words = ['run', '--no-sync', '--project', ROOT, 'python', join(ROOT, 'scripts/film.py')]
  execFileSync('uv', [...words, FOLDER, join(IMAGES, 'film.webp')], { stdio: 'inherit' })
})

test.describe(() => {
  test.use({ viewport: { width: 1120, height: 600 }, deviceScaleFactor: 2 })

  /** What other sites show beside a link. They show it small, so everything in it is large. */
  test('social', async ({ editor, page }) => {
    await begin({ page, editor })
    await editor.openTemplate('Count trees on a map', 17)
    await editor.button('Run').click()
    await expect(editor.lit('done', 'cached')).toHaveCount(15, RUN)
    await editor.step('count').locator('.preview > div').first().click()
    const viewer = page.getByRole('complementary', { name: 'Viewer' })
    await viewer.getByRole('button', { name: 'Use the whole window' }).click()
    const picture = viewer.locator('.picture')
    const name = await picture.getByText('Block 4', { exact: true }).boundingBox()
    if (!name) throw new Error('There is no Block 4')
    await page.mouse.move(name.x + 10, name.y + 30)
    for (let step = 0; step < 24; step += 1) await page.mouse.wheel(0, -17)
    await page.mouse.move(0, 0)
    await page.waitForTimeout(1500) // until all parts of the map are there
    await closeMessages(page)
    const map = (await picture.screenshot()).toString('base64')
    const icon = readFileSync(join(ROOT, 'frontend/public/icon.svg')).toString('base64')

    const paper = await page.context().newPage()
    await paper.setViewportSize({ width: 640, height: 320 })
    await paper.setContent(`<style>
      body { margin: 0; height: 100vh; overflow: hidden; color: #fff; font-family: 'Segoe UI', system-ui }
      body > * { position: absolute }
      .map { right: 0; top: 0; height: 100% }
      .shade { inset: 0; background: linear-gradient(90deg, #0b3b37 34%, #0b3b37d9 48%, #0b3b3700 72%) }
      header { left: 36px; top: 44px; width: 260px }
      h1 { margin: 14px 0 10px; font-size: 44px; line-height: 1; letter-spacing: -1px }
      p { margin: 0; font-size: 18.5px; line-height: 1.32; text-wrap: balance }
      small { left: 36px; bottom: 16px; font-size: 8.5px; color: #a7d3cc }
    </style>
    <img class="map" src="data:image/png;base64,${map}"><div class="shade"></div>
    <header><img src="data:image/svg+xml;base64,${icon}" width="56"><h1>Nodoscope</h1>
      <p>Turn drone and microscope images into counts, sizes and maps that someone else can check</p></header>
    <small>Map: photos by Sergio Vélez and others, CC BY 4.0</small>`)
    await paper.screenshot({ path: join(IMAGES, 'social.jpg'), type: 'jpeg', quality: 88 })
  })
})
