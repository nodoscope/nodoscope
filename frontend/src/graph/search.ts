import type { NodeInfo } from '../api/contracts.gen'

/** Nodes that contain every word of the query, the best first. An empty query finds all, in their usual order. */
export function search(nodes: NodeInfo[], query: string): NodeInfo[] {
  const words = plain(query).split(/\s+/).filter(Boolean)
  if (!words.length) return nodes
  return nodes
    .map((info, order) => ({ info, order, score: score(info, words) }))
    .filter((hit) => hit.score > 0)
    .sort((a, b) => b.score - a.score || a.order - b.order)
    .map((hit) => hit.info)
}

function score(info: NodeInfo, words: string[]): number {
  const name = plain(info.name)
  // People also search for a method ("otsu"), a setting ("sigma") or what comes out ("table").
  const settings = plain(
    info.params.flatMap((param) => [param.label, ...param.choices.map((choice) => choice.label)]).join(' '),
  )
  const ports = plain([...info.inputs, ...info.outputs].map((port) => `${port.label} ${port.type}`).join(' '))
  const rest = plain(`${info.category} ${info.id} ${info.help}`)
  let total = 0
  for (const word of words) {
    const best =
      (name.startsWith(word) && 100) ||
      (starts(name, word) && 60) ||
      (name.includes(word) && 40) ||
      (starts(settings, word) && 25) ||
      (starts(ports, word) && 15) ||
      (starts(rest, word) && 10) ||
      (rest.includes(word) && 5) ||
      (inOrder(name, word) && 2) ||
      0
    if (!best) return 0
    total += best
  }
  return total
}

const plain = (text: string): string => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')

/** Does a word of the text start with this? */
const starts = (text: string, word: string): boolean =>
  text.startsWith(word) || new RegExp(`[^\\p{L}\\p{N}]${literal(word)}`, 'u').test(text)

const literal = (word: string): string => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** "thrsh" finds "threshold". */
function inOrder(name: string, word: string): boolean {
  if (word.length < 3) return false
  let at = -1
  for (const letter of word) {
    at = name.indexOf(letter, at + 1)
    if (at < 0) return false
  }
  return true
}
