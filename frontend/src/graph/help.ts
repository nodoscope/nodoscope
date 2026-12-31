import type { NodeInfo } from '../api/contracts.gen'
import type { Catalog } from './catalog'

// The help of a node, as its author has written it: paragraphs, points that begin with "-", and words in **bold**.

/** Some words. `type`: the kind of node that they are the name of */
export type Words = { text: string; strong?: true; type?: string }
export type Part = { words: Words[] } | { points: Words[][] }

export function helpOf(catalog: Catalog, info: NodeInfo): Part[] {
  const read = reader(catalog, info)
  return info.help.split(/\n{2,}/).flatMap((paragraph) => {
    const [text, ...points] = ` ${paragraph.replace(/^(?=- )/, '\n')}`.split(/\n- /).map(oneLine)
    return [
      ...(text ? [{ words: read(text) }] : []),
      ...(points.length ? [{ points: points.map((point) => read(point)) }] : []),
    ]
  })
}

/** What an author says about a setting or an input. */
export const wordsOf = (catalog: Catalog, info: NodeInfo, text: string): Words[] => reader(catalog, info)(text)

const oneLine = (text: string) => text.replace(/\s+/g, ' ').trim()

/** The first time that a text names another node, the name leads to it. */
function reader({ nodes }: Catalog, info: NodeInfo) {
  const others = new Map(nodes.filter(({ id }) => id !== info.id).map(({ id, name }) => [name, id]))
  const names = nameIn([...others.keys()])
  return (text: string): Words[] =>
    text.split('**').flatMap((part, place) => {
      const strong = place % 2 ? { strong: true as const } : {}
      return part
        .split(names)
        .filter(Boolean)
        .map((piece): Words => {
          const type = others.get(piece)
          others.delete(piece)
          return { text: piece, ...strong, ...(type && { type }) }
        })
    })
}

/**
 * A name of several words is always the node. One such as Threshold is only a name in the middle of a sentence, because
 * at its beginning every word has a capital letter.
 */
function nameIn(names: string[]): RegExp {
  const inOrder = [...names].sort((a, b) => b.length - a.length).map((name) => name.replace(/[^\p{L}\p{N} ]/gu, '\\$&'))
  const long = inOrder.filter((name) => name.includes(' ')).join('|') || '(?!)'
  const short = inOrder.filter((name) => !name.includes(' ')).join('|') || '(?!)'
  return new RegExp(
    `((?<![\\p{L}\\p{N}])(?:${long})(?![\\p{L}\\p{N}])|(?<=[\\p{Ll}\\p{N},] )(?:${short})(?![\\p{L}\\p{N}]))`,
    'u',
  )
}
