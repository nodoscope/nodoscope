import { type ChildProcess, spawn, spawnSync } from 'node:child_process'
import { once } from 'node:events'
import { mkdirSync } from 'node:fs'
import { join, resolve } from 'node:path'

export const ROOT = resolve(import.meta.dirname, '../..')
const WINDOWS = process.platform === 'win32'

export type Environment = Record<string, string>

/** The real server, as a user starts it, with a folder of its own. */
export class Server {
  readonly address: string
  readonly key: string
  /** Where it was started. Tests put their own files here. */
  readonly work: string
  readonly #process: ChildProcess
  readonly #output: { text: string }

  private constructor(process: ChildProcess, output: { text: string }, work: string, link: URL) {
    this.#process = process
    this.#output = output
    this.work = work
    this.address = link.origin
    this.key = link.searchParams.get('key') ?? ''
  }

  /** Everything that it wrote until now. */
  get said(): string {
    return this.#output.text
  }

  /** `name` becomes a folder. It should have a space in it, like those of many users. */
  static async start(name: string, environment: Environment): Promise<Server> {
    const folder = join(process.env.NODOSCOPE_E2E ?? '', name)
    const [home, work] = [join(folder, 'home'), join(folder, 'work')]
    for (const each of [home, work]) mkdirSync(each, { recursive: true })
    const words = ['run', '--no-sync', '--project', ROOT, 'nodoscope', 'edit', '--no-browser', '--workers', '2']
    const started = spawn('uv', words, {
      cwd: work,
      env: { ...process.env, ...environment, NODOSCOPE_HOME: home, PYTHONUNBUFFERED: '1', PYTHONUTF8: '1' },
      stdio: ['ignore', 'pipe', 'pipe'],
      detached: !WINDOWS, // a group of processes, so that all of them can be stopped at once
    })
    const output = { text: '' }
    const link = await new Promise<URL>((found, failed) => {
      const hear = (text: Buffer) => {
        output.text += text
        const address = /http:\S+\?key=\S+(?=\s)/.exec(output.text)
        if (address) found(new URL(address[0]))
      }
      started.stdout.on('data', hear)
      started.stderr.on('data', hear)
      started.once('error', failed)
      started.once('exit', (code) => failed(new Error(`The server ended with exit code ${code}:\n${output.text}`)))
    })
    return new Server(started, output, work, link)
  }

  async stop(): Promise<void> {
    const { pid, exitCode, signalCode } = this.#process
    if (pid === undefined || exitCode !== null || signalCode !== null) return
    const ended = once(this.#process, 'exit')
    // It reports an error if one of the processes has just ended by itself. What counts is that the server ends.
    if (WINDOWS) spawnSync('taskkill', ['/pid', String(pid), '/t', '/f'], { stdio: 'ignore' })
    else process.kill(-pid, 'SIGTERM')
    await ended
  }
}
