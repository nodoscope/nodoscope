// Seen from far away, the names of nodes and frames are drawn larger. So a workflow can be read at every zoom.

const FAR = 0.65 // from this zoom down, the usual names are too small
const READABLE = 11 // pixels of the screen
const LARGEST = 40 // pixels of the canvas. A name has to fit into its node
const TINY = 0.45 // here nobody can read the names of ports

/** How large names are drawn, in pixels of the canvas. null: as always */
export const nameSize = (zoom: number): number | null =>
  zoom > FAR ? null : Math.min(LARGEST, Math.round(READABLE / zoom))

/** The names of ports would only look untidy below the large name. */
export const hidesPorts = (zoom: number): boolean => zoom < TINY
