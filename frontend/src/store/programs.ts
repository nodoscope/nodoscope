import { create } from 'zustand'
import { ask } from '../api/ask'
import type { ProgramInfo, ProgramName } from '../api/contracts.gen'
import { attempt } from './screen'

// Programs of their own that some nodes need, such as OpenDroneMap. Here means: it is installed, or its service runs.

type Programs = { [name in ProgramName]?: ProgramInfo }

export const usePrograms = create<Programs>()(() => ({}))

/** Counts the news. An answer to a question from before the last one is an old one. */
let heard = 0

export function hearOfProgram(program: ProgramInfo) {
  heard += 1
  usePrograms.setState({ [program.id]: program })
}

async function question(id: ProgramName, method: 'GET' | 'POST') {
  const before = heard
  const program = await ask<ProgramInfo>(`/api/programs/${id}`, { method })
  if (heard === before) hearOfProgram(program)
}

/** Is it ready now? The user can install, start and end it without Nodoscope. */
export const lookAtProgram = (id: ProgramName) => question(id, 'GET').catch(() => {}) // nobody has asked for this

export const startProgram = (id: ProgramName) => attempt(() => question(id, 'POST'))
