import { defineConfig, devices } from '@playwright/test'
import base from './playwright.config'

// Makes the pictures of the editor in documentation/images/ again: npm run pictures, or npm run pictures -- -g report
// And the film in the README: npm run film

export default defineConfig(base, {
  testMatch: ['pictures.ts', 'film.ts'],
  workers: 1,
  reporter: 'list',
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 760 }, deviceScaleFactor: 1.5 },
    },
  ],
})
