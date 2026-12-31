import { StickyNote } from 'lucide-react'
import { middle } from '../canvas/view'
import { ChooseFiles } from '../dialogs/ChooseFiles'
import { filesMissing } from '../graph/files'
import { type Block, guideOf, type Piece } from '../graph/guide'
import type { Port } from '../graph/types'
import { t } from '../i18n'
import { addNote, workOn } from '../store/actions'
import { useFlow } from '../store/flow'
import { useLibrary, useTitle } from '../store/library'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { ManualLink } from '../ui/ManualLink'

/** What the workflow does, and what to do with it: its notes, in a size that can be read. */
export function Guide() {
  const graph = useFlow((flow) => flow.graph)
  const catalog = useLibrary((library) => library.catalog)
  const sections = guideOf(catalog, graph)
  const [missing] = filesMissing(catalog, graph)
  return (
    <div className="min-h-0 flex-1 cursor-text select-text space-y-3 overflow-y-auto p-4 leading-relaxed">
      <h2 className="font-semibold text-sm">{graph.name || t('file.unnamed')}</h2>
      {graph.description && <p className="text-soft">{graph.description}</p>}
      <ManualLink page={`template/${graph.name}`} className="link block">
        {t('manual.template')}
      </ManualLink>
      {missing && <Missing {...missing} />}
      {sections.map(({ note, blocks }) => (
        <section key={note} className="space-y-2 border-line border-t pt-3">
          {blocks.map((block, place) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: only their places tell them apart
            <Paragraph key={place} block={block} />
          ))}
        </section>
      ))}
      {!sections.length && (
        <div className="space-y-2 border-line border-t pt-3">
          <p className="text-soft">{t('guide.none')}</p>
          <Button icon={StickyNote} onClick={() => addNote(middle())}>
            {t('note.add')}
          </Button>
        </div>
      )}
    </div>
  )
}

const Paragraph = ({ block }: { block: Block }) =>
  'steps' in block ? (
    <ol className="list-decimal space-y-2 pl-5 marker:font-semibold marker:text-brand">
      {block.steps.map(({ number, pieces }) => (
        <li key={number} value={number}>
          <Text pieces={pieces} />
        </li>
      ))}
    </ol>
  ) : (
    <p>
      <Text pieces={block.pieces} />
    </p>
  )

/** The name of a node leads to it. */
const Text = ({ pieces }: { pieces: Piece[] }) =>
  pieces.map(({ text, node }, place) =>
    node ? (
      <button
        // biome-ignore lint/suspicious/noArrayIndexKey: only their places tell them apart
        key={place}
        type="button"
        data-tip={t('node.goTo')}
        onClick={() => workOn(node)}
        className="link"
      >
        {text}
      </button>
    ) : (
      text
    ),
  )

/** Without files, no step of the guide leads anywhere. */
const Missing = (port: Port) => (
  <Box look="warn" text={t('guide.files', { node: useTitle(port.node) ?? '' })}>
    <ChooseFiles {...port} small className="mt-1.5" />
  </Box>
)
