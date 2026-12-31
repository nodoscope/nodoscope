import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import type { ProxyOptions } from 'vite'
import { defineConfig } from 'vitest/config'

/**
 * While you work on the editor: start `nodoscope edit --no-browser`, then `npm run dev`. The page comes from Vite, and
 * everything else from that server. It uses the same folder as the server (NODOSCOPE_HOME) to find the key.
 */
function server(): Record<string, ProxyOptions> {
  const target = process.env.NODOSCOPE_SERVER ?? 'http://127.0.0.1:8733'
  const file = join(process.env.NODOSCOPE_HOME ?? '', 'key')
  const key = existsSync(file) ? readFileSync(file, 'utf8').trim() : ''
  return {
    '/api': { target, ws: true, headers: { authorization: `Bearer ${key}`, origin: target } },
    '/manual': { target, headers: { origin: target } },
  }
}

export default defineConfig(({ command, mode }) => ({
  plugins: [react(), tailwindcss()],
  // The Python package serves the built editor, so it is written straight into that package. Git ignores it.
  build: {
    outDir: '../packages/nodoscope/src/nodoscope/web',
    emptyOutDir: true,
    license: { fileName: 'licences.md' }, // of the libraries that become part of the editor. They ask for it
    // The functions keep their names, so that a problem report says in which part of the page something went wrong.
    rolldownOptions: { output: { minify: { compress: true, mangle: { keepNames: true } } } },
    // The demo on the web site is the same editor with another first file. scripts/demo.py needs it.
    ...(mode === 'demo' && { outDir: '../.cache/demo', rolldownOptions: { input: 'demo.html' } }),
  },
  base: mode === 'demo' ? './' : '/', // it isn't at the top of the site
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: command === 'serve' && mode !== 'test' ? server() : undefined,
  },
  // Tests of plain logic need no browser. Component tests start with: // @vitest-environment jsdom
  test: { include: ['src/**/*.test.{ts,tsx}'], setupFiles: ['src/test/setup.ts'] },
}))
