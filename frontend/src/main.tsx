import { type ErrorInfo, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { confess } from './api/ask'
import './index.css'
import { Stopped } from './panels/Stopped'
import { startSession } from './store/session'
import { Safe } from './ui/Safe'

const root = document.getElementById('root')
if (!root) throw new Error('index.html has no #root element')

window.addEventListener('error', ({ error }) => error && confess(error)) // without one, the browser only warns
window.addEventListener('unhandledrejection', ({ reason }) => confess(reason))
const tell = (problem: unknown, { componentStack }: ErrorInfo) => {
  console.error(problem)
  confess(problem, componentStack ?? '')
}

startSession()
createRoot(root, { onCaughtError: tell, onUncaughtError: tell }).render(
  <StrictMode>
    <Safe instead={() => <Stopped />}>
      <App />
    </Safe>
  </StrictMode>,
)
