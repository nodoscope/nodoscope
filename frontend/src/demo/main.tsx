import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../index.css'
import { reach } from '../api/reach'
import { useScreen } from '../store/screen'
import { playFrom } from './answers'
import { Bar, type State } from './Bar'
import type { Recording } from './standin'

// The demo on the web site: the editor as it is, with a recording in place of a server.

const RECORDING = 'recording' // the folder beside this page
/** Pixels that a window needs, so that there is enough room for the canvas beside the guide, and beside both */
const [GUIDE, BOTH] = [900, 1600]

const place = document.getElementById('bar')
if (!place) throw new Error('demo.html has no #bar element')
const bar = createRoot(place)
const show = (state: State, scenes: Recording['scenes'] = []) =>
  bar.render(
    <StrictMode>
      <Bar state={state} templates={scenes.map(({ template }) => template)} />
    </StrictMode>,
  )

reach.manual = 'https://nodoscope.github.io/docs/' // the same pages as in the manual inside the program
show('loading')
try {
  const answer = await fetch(`${RECORDING}/recording.json`)
  const recording: Recording = await answer.json()
  playFrom(recording, RECORDING)
  const wanted = new URLSearchParams(location.search).get('show')
  if (wanted || !sessionStorage.getItem('nodoscope.draft')) {
    const ids = recording.scenes.map(({ template }) => template.id)
    const first = ids.find((id) => id === wanted) ?? ids[0]
    history.replaceState(null, '', `?handover=${first}`) // store/session.ts opens it, as it does for an assistant
    // Where the viewer is closed, a click on a picture opens it. The guide says so.
    useScreen.setState({ panel: innerWidth > GUIDE ? 'guide' : null, viewer: innerWidth > BOTH })
  }
  await import('../main')
  show('ready', recording.scenes)
} catch (problem) {
  console.error(problem)
  show('broken')
}
