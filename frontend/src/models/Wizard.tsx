import { type ReactNode, useId, useState } from 'react'
import type { FileEntry, ModelCard, ModelOutput } from '../api/contracts.gen'
import { NumberControl, Setting } from '../canvas/fields/Field'
import { setting } from '../canvas/fields/setting'
import { Browser, FileRow, Folders, Others, useFolder } from '../dialogs/Browser'
import { type TextKey, t } from '../i18n'
import { size } from '../i18n/time'
import { lengths, unitText } from '../i18n/units'
import { catalog } from '../store/library'
import { useModels } from '../store/models'
import { openDialog } from '../store/screen'
import { anotherFile, changeCard, chooseFile, choosePicture, findWay, finish, useWizard } from '../store/wizard'
import { Box } from '../ui/Box'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { ManualLink } from '../ui/ManualLink'
import { About } from './About'
import {
  type Brightness,
  brightnessOf,
  isBlueFirst,
  isColoured,
  isForPixels,
  type Mistake,
  mistakesIn,
  NETWORKS,
  namesIn,
  type Slots,
  turned,
  waysFor,
  withBrightness,
} from './card'
import { Trial } from './Trial'

const close = () => openDialog(null)

/** How the user brings a network: they choose its file, and see in an image whether its description is right. */
export function Wizard() {
  const { card, draft, wanted, again, to, at, busy, trouble, slots } = useWizard()
  const [choosing, setChoosing] = useState(false)
  const page = !card ? 'file' : choosing ? 'image' : 'card'
  const title = () => {
    if (wanted) return t('wizard.title.wanted', { name: wanted.name })
    if (again) return t('wizard.title.again', { name: again.name })
    return t(page === 'image' ? 'wizard.title.image' : 'wizard.title')
  }
  const uses = to || at
  const here = useModels(({ all }) => !!draft?.known && all?.[draft.card.id]?.state === 'here')
  const end = () => {
    if (again) return t('file.save')
    if (here) return t('models.use')
    return t(uses ? 'wizard.addUse' : 'wizard.add')
  }
  return (
    <Dialog
      title={title()}
      size={page === 'card' ? 'w-[74rem]' : 'w-[54rem]'}
      page={page}
      stays
      onClose={close}
      footer={
        <>
          {page === 'card' && !again && (
            <Button className="mr-auto" onClick={anotherFile}>
              {t('wizard.file.change')}
            </Button>
          )}
          {page === 'image' && <Button onClick={() => setChoosing(false)}>{t('wizard.back')}</Button>}
          <Button onClick={close}>{t('cancel')}</Button>
          {page === 'card' && card && (uses || !here) && (
            <Button look="main" disabled={!!busy || mistakesIn(card, slots).length > 0} onClick={() => void finish()}>
              {end()}
            </Button>
          )}
        </>
      }
    >
      {trouble && (
        <div role="alert" className="mb-3">
          <Box look="bad" text={trouble.message} hint={trouble.hint} />
        </div>
      )}
      {page === 'file' && <ChooseNetwork />}
      {page === 'image' && (
        <Choice
          purpose="images"
          endings={catalog().byId.get('core.load_images')?.inputs[0]?.picker?.endings ?? []}
          pictures
          onChoose={({ name, path }) => {
            choosePicture({ name, file: path })
            setChoosing(false)
          }}
        />
      )}
      {page === 'card' && card && (
        <div className="grid h-[min(66vh,42rem)] grid-cols-[22rem_1fr] gap-6 max-[900px]:h-auto max-[900px]:grid-cols-1">
          {draft?.known ? <Known card={card} here={here} /> : <Form card={card} />}
          <Trial onChoose={() => setChoosing(true)} />
        </div>
      )}
    </Dialog>
  )
}

// --- files ---

function ChooseNetwork() {
  const { wanted, busy } = useWizard()
  const { name = '', bytes = 0 } = wanted?.file ?? {}
  return (
    <>
      <p className="mb-3 max-w-prose text-soft">
        {wanted ? t('wizard.file.wanted', { file: name, size: size(bytes) }) : t('wizard.file.about')}{' '}
        {!wanted && (
          <ManualLink page="guide/models" at="add-your-own">
            {t('manual.models')}
          </ManualLink>
        )}
      </p>
      {busy ? (
        <p role="status" className="grid h-[min(56vh,34rem)] place-content-center text-soft">
          {t('wizard.looking')}
        </p>
      ) : (
        <Choice purpose="models" endings={NETWORKS} onChoose={({ path }) => void chooseFile(path)} />
      )}
    </>
  )
}

type ChoiceProps = {
  purpose: string
  endings: string[]
  pictures?: boolean
  onChoose: (file: FileEntry) => void
}

/** One file. A click takes it. */
function Choice({ purpose, endings, pictures = false, onChoose }: ChoiceProps) {
  const folder = useFolder(purpose, endings)
  const { view, go } = folder
  return (
    <Browser folder={folder} samples={pictures}>
      {view && (
        <>
          <Folders view={view} go={go} />
          {view.files.map((file) => (
            <FileRow key={file.path} file={file} picture={pictures} onClick={() => onChoose(file)} />
          ))}
          <Others view={view} kinds={endings.join(', ')} />
        </>
      )}
    </Browser>
  )
}

// --- the description ---

/** Somebody has described this file already. */
const Known = ({ card, here }: { card: ModelCard; here: boolean }) => (
  <section aria-label={card.name} className="min-h-0 space-y-3 overflow-y-auto pr-2">
    <h3 className="font-semibold text-base">{card.name}</h3>
    <p>{t(here ? 'wizard.known.here' : 'wizard.known')}</p>
    <About card={card} />
  </section>
)

function Form({ card }: { card: ModelCard }) {
  const { slots, draft } = useWizard()
  const pixels = isForPixels(card)
  const mistakes = mistakesIn(card, slots)
  const wrong = (about: Mistake['about']) => mistakes.find((each) => each.about === about)
  const unknown = !!draft?.open?.includes('classes')
  return (
    <section aria-label={t('wizard.card')} className="min-h-0 space-y-4 overflow-y-auto pr-2 pl-0.5">
      <Text
        label={t('wizard.name')}
        value={card.name}
        most={80}
        first
        wrong={wrong('name')}
        change={(name) => changeCard({ name })}
      />
      <Names card={card} slots={slots} unknown={unknown} wrong={wrong('classes')} />
      <Sees card={card} />
      <div className="-mx-3">
        <Setting
          param={setting('number', 'wizard.score', {
            ...SCORES,
            ...(pixels ? { min: 0, help: t('wizard.score.pixels') } : { help: t('wizard.score.about') }),
          })}
          value={card.score ?? 0.5}
          change={(score) => changeCard({ score: Number(score) })}
        />
      </div>
      <Settings card={card} />
      <ForOthers card={card} wrong={wrong('page')} />
    </section>
  )
}

/** Of objects, the network says everything from here on, so that the user can try another limit without waiting. */
const SCORES = { min: 0.05, max: 0.95, step: 0.01, slider: true }

/** Opens below its title, which goes to the top, so that everything in it can be seen. */
const More = ({ title, children }: { title: string; children: ReactNode }) => (
  <details onToggle={({ currentTarget: box }) => box.open && box.scrollIntoView()}>
    <summary className="font-medium hover:text-brand">{title}</summary>
    {children}
  </details>
)

type TextProps = {
  label: string
  value: string
  change: (value: string) => void
  help?: string
  wrong?: Mistake
  lines?: number
  most?: number
  /** It gets the focus */
  first?: boolean
  /** What many people write here */
  usual?: string[]
}

function Text({ label, value, change, help, wrong, lines = 1, most, first, usual }: TextProps) {
  const id = useId()
  const about = [wrong && `${id}w`, help && `${id}h`].filter(Boolean).join(' ')
  const shared = {
    id,
    value,
    maxLength: most,
    spellCheck: false,
    'data-first': first || undefined,
    'aria-invalid': !!wrong,
    'aria-describedby': about || undefined,
    className: 'field',
  }
  return (
    <div>
      <label htmlFor={id} className="mb-1 block font-medium">
        {label}
      </label>
      {lines > 1 ? (
        <textarea {...shared} rows={lines} onChange={(event) => change(event.target.value)} />
      ) : (
        <input
          {...shared}
          type="text"
          list={usual && `${id}l`}
          onChange={(event) => change(event.target.value)}
          className="field h-7.5!"
        />
      )}
      {usual && (
        <datalist id={`${id}l`}>
          {usual.map((each) => (
            <option key={each} value={each} />
          ))}
        </datalist>
      )}
      {wrong && (
        <p id={`${id}w`} className="mt-1 text-bad">
          {t(wrong.text, { name: wrong.name ?? '' })}
        </p>
      )}
      {help && (
        <p id={`${id}h`} className="mt-1 text-soft text-xs">
          {help}
        </p>
      )}
    </div>
  )
}

type NamesProps = { card: ModelCard; slots: Slots; unknown: boolean; wrong?: Mistake }

/** One line for each thing that the network can tell apart. */
function Names({ card: { classes }, slots, unknown, wrong }: NamesProps) {
  const [typed, setTyped] = useState<string | null>(null)
  // What the user has just typed can have an empty line at its end. The network can add names too.
  const mine = typed !== null && namesIn(typed, slots).join('\n') === classes.join('\n')
  const single = slots.n === 1 && !slots.more
  const help = single
    ? unknown
      ? 'wizard.names.single'
      : null
    : unknown
      ? 'wizard.names.unknown'
      : 'wizard.names.about'
  return (
    <Text
      label={t('wizard.names')}
      value={mine ? typed : classes.join('\n')}
      lines={single ? 1 : Math.min(6, Math.max(3, classes.length))}
      help={help ? t(help) : undefined}
      wrong={wrong}
      change={(text) => {
        setTyped(text)
        changeCard({ classes: namesIn(text, slots) })
      }}
    />
  )
}

/** Whole images or parts of them, and how large the pixels of those were. */
function Sees({ card }: { card: ModelCard }) {
  const { trial } = useWizard()
  const id = useId()
  const { looks_at, input, pixel_size: metres = null, unit = 'cm' } = card
  const factor = lengths().find(([name]) => name === unit)?.[1] ?? 1
  const small = { width: input.width, height: input.height }
  const whole = trial
    ? t('wizard.sees.image.now', { ...small, from: t('size.pixels', { width: trial.width, height: trial.height }) })
    : t('wizard.sees.image.about', small)
  const way = (value: 'image' | 'tiles', name: string, about: string) => (
    <label className="flex gap-2">
      <input
        type="radio"
        name={id}
        checked={looks_at === value}
        onChange={() => changeCard({ looks_at: value })}
        className="mt-0.5 shrink-0 self-start"
      />
      <span>
        {name}
        <span className="block text-soft text-xs">{about}</span>
      </span>
    </label>
  )
  return (
    <fieldset className="space-y-1.5">
      <legend className="mb-1 font-medium">{t('wizard.sees')}</legend>
      {way('image', t('wizard.sees.image'), whole)}
      {way('tiles', t('wizard.sees.tiles'), t('wizard.sees.tiles.about'))}
      {looks_at === 'tiles' && (
        <div className="pl-5.5">
          <div className="flex items-center gap-2">
            <label htmlFor={`${id}p`} className="flex-1">
              {t('wizard.pixel')}
            </label>
            <span className="w-20">
              <NumberControl
                id={`${id}p`}
                param={setting('number', 'wizard.pixel', { optional: true, min: 0 })}
                value={metres && metres / factor}
                change={(value) => changeCard({ pixel_size: value ? Number(value) * factor : null })}
              />
            </span>
            <select
              aria-label={t('wizard.pixel.unit')}
              value={unit}
              onChange={(event) => {
                const [name, other] = lengths().find(([each]) => each === event.target.value) ?? ['cm', 0.01]
                // The number stays as it was typed.
                changeCard({ unit: name as ModelCard['unit'], pixel_size: metres && (metres / factor) * other })
              }}
              className="field w-auto!"
            >
              {lengths().map(([name]) => (
                <option key={name} value={name}>
                  {unitText(name)}
                </option>
              ))}
            </select>
          </div>
          <p className="mt-1 text-soft text-xs">{t('wizard.pixel.about')}</p>
        </div>
      )}
    </fieldset>
  )
}

/** What only the person knows who made the network, or somebody who tries. */
function Settings({ card }: { card: ModelCard }) {
  const { trying, picture, draft, slots } = useWizard()
  const { input, output, looks_at, overlap = null } = card
  const pixels = isForPixels(card)
  const light = brightnessOf(input)
  const ways = [...waysFor(input), ...(light === 'own' ? [light] : [])]
  const out = (more: Partial<ModelOutput>) => changeCard({ output: { ...output, ...more } })
  const choice = (label: TextKey, values: Record<string, string>) =>
    setting('choice', label, { choices: Object.entries(values).map(([value, name]) => ({ value, label: name })) })
  return (
    <More title={t(pixels ? 'wizard.settings.pixels' : 'wizard.settings')}>
      <div className="mt-2 space-y-1">
        <div className="flex items-start gap-3 pb-1">
          <p className="min-w-0 flex-1 text-soft text-xs">
            {t(draft?.maker ? 'wizard.search.known' : 'wizard.search.about', { maker: draft?.maker ?? '' })}
          </p>
          <Button small disabled={!picture || trying === 'search'} onClick={findWay}>
            {t('wizard.search')}
          </Button>
        </div>
        <div className="-mx-3">
          <Setting
            param={choice('wizard.light', Object.fromEntries(ways.map((way) => [way, t(`light.${way}`)])))}
            value={light}
            change={(way) => {
              if (way !== 'own') changeCard({ input: withBrightness(input, way as Exclude<Brightness, 'own'>) })
            }}
          />
          {isColoured(input) && (
            <Setting
              param={choice('wizard.order', { red: t('wizard.order.red'), blue: t('wizard.order.blue') })}
              value={isBlueFirst(input) ? 'blue' : 'red'}
              change={() => changeCard({ input: turned(input) })}
            />
          )}
          {looks_at === 'image' && (
            <Setting
              param={choice('wizard.fit', { stretch: t('wizard.fit.stretch'), pad: t('wizard.fit.pad') })}
              value={input.fit ?? 'stretch'}
              change={(fit) => changeCard({ input: { ...input, fit: fit === 'pad' ? 'pad' : 'stretch' } })}
            />
          )}
          {!pixels && (
            <>
              <Setting
                param={choice('wizard.corners', { ltrb: t('wizard.corners.ltrb'), centre: t('wizard.corners.centre') })}
                value={output.corners ?? 'ltrb'}
                change={(corners) => out({ corners: corners === 'centre' ? 'centre' : 'ltrb' })}
              />
              <Setting
                param={choice('wizard.unit', { share: t('wizard.unit.share'), px: t('wizard.unit.px') })}
                value={output.unit ?? 'share'}
                change={(unit) => out({ unit: unit === 'px' ? 'px' : 'share' })}
              />
            </>
          )}
          {/* If a network only gives the number of a class, there are no scores. */}
          {!(pixels && slots.more) && (
            <Setting
              param={choice('wizard.finish', {
                none: t('wizard.finish.none'),
                sigmoid: t('wizard.finish.sigmoid'),
                softmax: t('wizard.finish.softmax'),
              })}
              value={output.finish ?? 'none'}
              change={(finish) => out({ finish: finish as ModelOutput['finish'] })}
            />
          )}
          {!pixels && (
            <Setting
              param={setting('number', 'wizard.overlap', { ...OVERLAPS, help: t('wizard.overlap.about') })}
              value={overlap}
              change={(value) => changeCard({ overlap: value === null ? null : Number(value) })}
            />
          )}
        </div>
      </div>
    </More>
  )
}

const OVERLAPS = { min: 0.01, max: 0.99, step: 0.05, optional: true }

const LICENCES = ['Apache-2.0', 'MIT', 'BSD-3-Clause', 'CC0-1.0', 'CC-BY-4.0', 'CC-BY-NC-4.0', 'AGPL-3.0']

/** Workflows carry this along, so that nobody has to ask. */
function ForOthers({ card, wrong }: { card: ModelCard; wrong?: Mistake }) {
  const id = useId()
  const text = (name: 'about' | 'licence' | 'trained_on' | 'accuracy' | 'page', more: Partial<TextProps> = {}) => (
    <Text
      label={t(`wizard.others.${name}`)}
      value={card[name] ?? ''}
      change={(value) => changeCard({ [name]: value })}
      {...more}
    />
  )
  return (
    <More title={t('wizard.others')}>
      <div className="mt-2 space-y-3">
        {text('about', { lines: 3, most: 1000 })}
        {text('licence', { usual: LICENCES })}
        <div>
          <label htmlFor={id} className="mb-1 block font-medium">
            {t('card.commercial')}
          </label>
          <select
            id={id}
            value={card.commercial ?? 'unclear'}
            onChange={(event) => changeCard({ commercial: event.target.value as ModelCard['commercial'] })}
            className="field h-7.5!"
          >
            {(['yes', 'unclear', 'no'] as const).map((may) => (
              <option key={may} value={may}>
                {t(`card.commercial.${may}`)}
              </option>
            ))}
          </select>
          {card.licence_note && <p className="mt-1 text-soft text-xs">{card.licence_note}</p>}
        </div>
        {text('trained_on')}
        {text('accuracy')}
        {text('page', { wrong })}
      </div>
    </More>
  )
}
