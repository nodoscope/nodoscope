import { mkdirSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { defineConfig, devices } from '@playwright/test'

// Runs the built editor, the same files that go into the Python package, on the real server. Every test file gets a
// server of its own, with nothing in its cache (see e2e/server.ts). Their folders stay after the tests, with the logs.

const PLACE = join(resolve(import.meta.dirname, '..'), '.cache', 'browser tests')

// This file is read by several processes. Only the first one begins anew.
if (!process.env.NODOSCOPE_E2E) {
  process.env.NODOSCOPE_E2E = PLACE
  rmSync(PLACE, { recursive: true, force: true, maxRetries: 5 })
  mkdirSync(PLACE, { recursive: true })
}

/** GitHub's computers sometimes stand still for half a minute, with everything on them: 10 seconds took 29 there. */
const PATIENCE = process.env.CI ? 60_000 : 10_000

export default defineConfig({
  testDir: 'e2e',
  timeout: 420_000,
  expect: { timeout: PATIENCE },
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: process.env.CI ? 1 : 2, // each needs about 1 GB of memory: a browser, a server, and its three processes
  reporter: 'line',
  use: {
    trace: 'retain-on-failure',
    actionTimeout: PATIENCE,
    // No node glides away from under the pointer. Playwright would try to click on it several times, and scroll the canvas
    // for that, which React Flow undoes. The tests about soft movements ask for them.
    contextOptions: { reducedMotion: 'reduce' },
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 768 } } }],
})
