import { isSingle, SHORTCUTS, shownKeys } from '../canvas/keys'
import { t } from '../i18n'
import { useLibrary } from '../store/library'
import { openDialog, useScreen } from '../store/screen'
import { Dialog } from '../ui/Dialog'
import { ManualLink } from '../ui/ManualLink'
import { Switch } from '../ui/Switch'
import { ProblemButton } from './ProblemButton'

const GROUPS = ['run', 'edit', 'nodes', 'view'] as const
const MOUSE = ['add', 'box', 'more', 'move', 'closer', 'wire', 'pull'] as const
/** Some keys mean something else in the viewer while the user draws there or counts. */
const DRAWING = {
  move: ['←', '↑', '→', '↓'],
  set: ['Enter'],
  straight: ['Shift'],
  back: ['Backspace'],
  remove: ['Delete'],
  stop: ['Esc'],
} as const

export function Help() {
  const single = useScreen((screen) => screen.singleKeys)
  const manual = useLibrary((library) => 'index' in library.manual)
  const problem = (
    <>
      <p className="mr-auto text-soft">
        <strong className="font-semibold text-ink">{t('problem')}</strong> {t('problem.about')}
      </p>
      <ProblemButton />
    </>
  )
  return (
    <Dialog title={t('help')} size="w-[52rem]" footer={problem} onClose={() => openDialog(null)}>
      <section
        data-first
        // biome-ignore lint/a11y/noNoninteractiveTabindex: with the focus here, the arrow keys move the list
        tabIndex={0}
        aria-label={t('help')}
        className="scroll-m-4 outline-none"
      >
        {manual && (
          <div className="mb-5 flex items-center gap-4 rounded-lg border border-line bg-card p-3">
            <p className="mr-auto">
              <strong className="font-semibold">{t('manual')}</strong>{' '}
              <span className="text-soft">{t('manual.about')}</span>
            </p>
            <ManualLink page="index" className="button main shrink-0">
              {t('manual.open')}
            </ManualLink>
          </div>
        )}
        <h3 className="mb-2 font-semibold text-sm">{t('keys')}</h3>
        <div className="mb-4 flex items-start gap-2.5">
          <Switch
            id="single-keys"
            value={single}
            change={(singleKeys) => useScreen.setState({ singleKeys })}
            aria-describedby="single-keys-about"
          />
          <p>
            <label htmlFor="single-keys" className="font-semibold">
              {t('keys.single')}
            </label>{' '}
            <span id="single-keys-about" className="text-soft">
              {t('keys.single.about')}
            </span>
          </p>
        </div>
        <div className="columns-2 gap-8 max-[700px]:columns-1">
          {GROUPS.map((group) => (
            <Group key={group} title={t(`keys.${group}`)}>
              {SHORTCUTS.filter((each) => each.group === group)
                .map((each) => ({
                  ...each,
                  keys: each.keys.filter((keys) => single || 'elsewhere' in each || !isSingle(keys)),
                }))
                .filter(({ keys }) => keys.length)
                .map(({ id, keys, text }) => (
                  <Row key={id} text={t(text)}>
                    {keys.map((each) => (
                      <kbd key={each}>{shownKeys(each)}</kbd>
                    ))}
                  </Row>
                ))}
            </Group>
          ))}
          <Group title={t('keys.draw')}>
            {(Object.keys(DRAWING) as (keyof typeof DRAWING)[]).map((name) => (
              <Row key={name} text={t(`keys.draw.${name}`)}>
                {DRAWING[name].map((each) => (
                  <kbd key={each}>{shownKeys(each)}</kbd>
                ))}
              </Row>
            ))}
          </Group>
          <Group title={t('mouse')}>
            {MOUSE.map((name) => (
              <Row key={name} text={t(`mouse.${name}`)}>
                <span className="text-soft">{t(`mouse.${name}.how`)}</span>
              </Row>
            ))}
          </Group>
        </div>
      </section>
    </Dialog>
  )
}

const Group = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <section className="mb-5 break-inside-avoid">
    <h4 className="mb-1 font-semibold">{title}</h4>
    <dl>{children}</dl>
  </section>
)

const Row = ({ text, children }: { text: string; children: React.ReactNode }) => (
  <div className="flex items-baseline justify-between gap-4 border-line border-b py-1">
    <dt>{text}</dt>
    <dd className="flex shrink-0 gap-1 text-right">{children}</dd>
  </div>
)
