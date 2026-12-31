/** Outlines of objects in pixels of their image. The format is in documentation/spec/http.md. */
export type Outlines = {
  /** For each outline the number of its row in the table */
  rows: Uint32Array
  /** Where the points of each outline begin, and at last where they end */
  starts: Uint32Array
  /** x and y of all points */
  points: Float32Array
  /** There are more than were asked for */
  more: boolean
}

export function decode(buffer: ArrayBuffer): Outlines {
  const bytes = new Uint8Array(buffer)
  const end = bytes.indexOf(10) + 1
  const { rings, points, more } = JSON.parse(new TextDecoder().decode(bytes.subarray(0, end)))
  const starts = end + 4 * rings
  const places = starts + 4 * (rings + 1)
  return {
    rows: new Uint32Array(buffer, end, rings),
    starts: new Uint32Array(buffer, starts, rings + 1),
    points: new Float32Array(buffer, places, 2 * points),
    more,
  }
}
