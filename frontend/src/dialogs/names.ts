import type { FolderView } from '../api/contracts.gen'

/** A file or folder in a folder of this computer. The server says how paths look there. */
export function inside(folder: string, name: string): string {
  const separator = folder.includes('\\') ? '\\' : '/'
  return `${folder}${folder.endsWith(separator) ? '' : separator}${name}`
}

/** The same name with a number behind it, if there is one like this already. `taken` holds them in small letters. */
export function free(name: string, taken: ReadonlySet<string>): string {
  let [found, number] = [name, 1]
  while (taken.has(found.toLowerCase())) {
    number += 1
    found = `${name}-${number}`
  }
  return found
}

/** Part of a name. A star stands for anything, as in patterns. */
export function fits(name: string, part: string): boolean {
  const pieces = part.toLowerCase().split('*')
  let at = 0
  for (const piece of pieces) {
    const found = name.toLowerCase().indexOf(piece, at)
    if (found < 0) return false
    at = found + piece.length
  }
  return true
}

/** The folder itself, or a pattern. New files in it take part from then on. */
export function wholeFolder(view: Pick<FolderView, 'path' | 'sample'>, part: string): string {
  const folder = view.sample ?? view.path
  if (!part) return folder
  const separator = view.sample || !folder.includes('\\') ? '/' : '\\'
  const literal = folder.replace(/[[*?]/g, '[$&]') // a folder may be called "plot [3]"
  return `${view.sample ? folder : literal}${folder.endsWith(separator) ? '' : separator}*${part}*`
}
