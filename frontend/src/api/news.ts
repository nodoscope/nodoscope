import { ask, Refused } from './ask'
import type { Hello, ModelGone, ModelNews, ProgramNews, RunNews, RunsChanged, SampleNews } from './contracts.gen'
import { reach } from './reach'

export type News = Hello | RunNews | RunsChanged | SampleNews | ProgramNews | ModelNews | ModelGone

/**
 * open: news arrive by themselves. polling: WebSockets don't work here, so the page asks every second.
 * lost: the server doesn't answer. locked: it doesn't know this browser.
 */
export type Line = 'connecting' | 'open' | 'polling' | 'lost' | 'locked'

type Listener = { news: (news: News) => void; line: (line: Line) => void }

const WAITS = [250, 500, 1000, 2000, 4000] // milliseconds before the next try
const POLL = 1000
const DEAF = 2 // this many sockets that never said anything, although the server answers

/** Listens until the returned function is called. After every interruption, the first news is a new `hello`. */
export function listen({ news, line }: Listener): () => void {
  let ended = false
  let tries = 0
  let deaf = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  let hangUp = () => {}

  function connect() {
    let heard = false
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    hangUp = reach.listen(`${scheme}://${location.host}/api/events`, {
      hear: (text) => {
        if (ended) return
        if (!heard) {
          heard = true
          deaf = 0
          line('open')
        }
        news(JSON.parse(text) as News)
      },
      end: () => {
        if (ended) return
        if (!heard) deaf += 1
        void look()
      },
    })
  }

  /** The socket is closed. Is the server still there? */
  async function look() {
    try {
      const hello = await ask<Hello>('/api/state')
      if (ended) return
      tries = 0
      if (deaf < DEAF) {
        connect()
        return
      }
      line('polling')
      news(hello)
      timer = setTimeout(look, POLL)
    } catch (problem) {
      if (ended) return
      line(problem instanceof Refused && problem.code === 'locked' ? 'locked' : 'lost')
      timer = setTimeout(look, WAITS[Math.min(tries, WAITS.length - 1)])
      tries += 1
    }
  }

  connect()
  return () => {
    ended = true
    clearTimeout(timer)
    hangUp()
  }
}
