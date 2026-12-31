import { ArrowLeft, Plus } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { Input, NodeInfo, Output } from '../api/contracts.gen'
import { helpOf, type Words, wordsOf } from '../graph/help'
import { isStep } from '../graph/types'
import { t } from '../i18n'
import { addFromList } from '../store/actions'
import { useFlow } from '../store/flow'
import { useLibrary } from '../store/library'
import { showAbout, useScreen } from '../store/screen'
import { Button } from '../ui/Button'
import { TYPE_ICON, typeInk } from '../ui/icons'
import { ManualLink } from '../ui/ManualLink'

/** What a kind of node does, with all that its author has written about it. */
export function AboutNode({ info }: { info: NodeInfo }) {
  const text = useRef<HTMLDivElement>(null)
  useSelection()
  // biome-ignore lint/correctness/useExhaustiveDependencies: another node begins at its beginning
  useEffect(() => {
    text.current?.scrollTo(0, 0) // new browsers return a promise, which React would take for a function to clean up
    // What was pressed is gone, in the list or in the text about another node.
    if (document.activeElement === document.body) text.current?.focus({ preventScroll: true })
  }, [info])
  const [main, more] = [false, true].map((advanced) => info.params.filter((param) => param.advanced === advanced))
  return (
    <>
      <div className="flex items-center justify-between border-line border-b p-2">
        <Button icon={ArrowLeft} small look="plain" onClick={() => useScreen.setState({ about: null })}>
          {t('about.all')}
        </Button>
        <Button icon={Plus} small onClick={() => addFromList(info)}>
          {t('about.add')}
        </Button>
      </div>
      <section
        ref={text}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: the keyboard can scroll it only if it has the focus
        tabIndex={0}
        aria-label={t('about.of', { name: info.name })}
        className="table-box min-h-0 flex-1 cursor-text select-text space-y-3 overflow-y-auto p-4 leading-relaxed"
      >
        <div>
          <p className="text-2xs text-faint uppercase tracking-wide">{info.category}</p>
          <h2 className="font-semibold text-sm">{info.name}</h2>
        </div>
        <Help info={info} />
        <List title={t('about.settings')} info={info} entries={main ?? []} />
        <List title={t('field.more')} info={info} entries={more ?? []} />
        <List title={t('node.needs')} info={info} entries={info.inputs} />
        <List title={t('node.gives')} info={info} entries={info.outputs} />
        <ManualLink page={`node/${info.id}`} className="link block border-line border-t pt-3">
          {t('manual.node')}
        </ManualLink>
      </section>
    </>
  )
}

/** Whoever selects another node wants to know about that one. */
function useSelection() {
  const chosen = useFlow(({ graph }) => {
    const [first, ...others] = graph.nodes.filter((node) => node.selected)
    return first && isStep(first) && !others.length ? `${first.data.type} ${first.id}` : ''
  })
  const before = useRef(chosen)
  useEffect(() => {
    if (chosen === before.current) return
    before.current = chosen
    if (chosen) showAbout(chosen.split(' ')[0] ?? null)
  }, [chosen])
}

/** `rest`: what comes after the first paragraph, where a click leads nowhere else */
export function Help({ info, rest = false }: { info: NodeInfo; rest?: boolean }) {
  const catalog = useLibrary((library) => library.catalog)
  return helpOf(catalog, info)
    .slice(rest ? 1 : 0)
    .map((part, place) =>
      'points' in part ? (
        // biome-ignore lint/suspicious/noArrayIndexKey: only their places tell them apart
        <ul key={place} className="list-disc space-y-1.5 pl-4 marker:text-faint">
          {part.points.map((words, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: only their places tell them apart
            <li key={index}>
              <Text words={words} leads={!rest} />
            </li>
          ))}
        </ul>
      ) : (
        // biome-ignore lint/suspicious/noArrayIndexKey: only their places tell them apart
        <p key={place}>
          <Text words={part.words} leads={!rest} />
        </p>
      ),
    )
}

/** The name of another node leads to what that one does. */
const Text = ({ words, leads = true }: { words: Words[]; leads?: boolean }) =>
  words.map(({ text, strong, type }, place) => {
    const Tag = strong ? 'strong' : 'span'
    return (
      // biome-ignore lint/suspicious/noArrayIndexKey: only their places tell them apart
      <Tag key={place}>
        {type && leads ? (
          <button type="button" className="link" onClick={() => showAbout(type)}>
            {text}
          </button>
        ) : (
          text
        )}
      </Tag>
    )
  })

type Entry = Pick<Input | Output, 'name' | 'label' | 'help'> & Partial<Pick<Input, 'type' | 'optional'>>

/** Settings whose name says everything aren't listed. */
function List({ title, info, entries }: { title: string; info: NodeInfo; entries: Entry[] }) {
  const catalog = useLibrary((library) => library.catalog)
  const shown = entries.filter(({ type, help }) => type || help)
  if (!shown.length) return null
  return (
    <section>
      <h3 className="border-line border-t pt-3 text-2xs text-faint uppercase tracking-wide">{title}</h3>
      <dl className="mt-1.5 space-y-2">
        {shown.map(({ name, label, help, type, optional }) => {
          const Icon = type && TYPE_ICON[type]
          return (
            <div key={name}>
              <dt className="flex items-center gap-1.5 font-medium">
                {Icon && <Icon size={13} aria-hidden="true" className="shrink-0" style={{ color: typeInk(type) }} />}
                {label}
                {type && optional && <span className="font-normal text-faint">{t('port.optional')}</span>}
              </dt>
              {help && (
                <dd className="text-soft">
                  <Text words={wordsOf(catalog, info, help)} />
                </dd>
              )}
            </div>
          )
        })}
      </dl>
    </section>
  )
}
