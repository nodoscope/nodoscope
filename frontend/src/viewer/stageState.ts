import { create } from 'zustand'

/** What this browser can do. It is known as soon as the first picture is drawn. */
export const useStage = create<{
  /** This browser can't use the graphics chip at all */
  missing: boolean
  /** The processor does the work of the graphics chip. Everything works, but slowly */
  slow: boolean
}>()(() => ({ missing: false, slow: false }))
