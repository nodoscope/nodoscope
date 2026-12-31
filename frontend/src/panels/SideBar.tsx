import { BookOpen, Boxes, BrainCircuit, CircleHelp, History, LayoutTemplate, type LucideIcon } from 'lucide-react'
import type { ComponentType } from 'react'
import { keysOf, type ShortcutId } from '../canvas/keys'
import { t } from '../i18n'
import { openDialog, type Panel, togglePanel, useScreen } from '../store/screen'
import { isOpen, useStatus } from '../store/status'
import { Guide } from './Guide'
import { Nodes } from './NodeList'
import { Runs } from './Runs'

const CONTENT: Record<Panel, ComponentType> = { nodes: Nodes, guide: Guide, runs: Runs }

/** Narrow buttons at the left edge, and the panel that they open. */
export function SideBar() {
  const panel = useScreen((screen) => screen.panel)
  const reading = useScreen((screen) => screen.panel === 'guide' || !!screen.about)
  const open = useStatus((status) => status.runs.filter((info) => isOpen(info) && !info.quiet).length)
  const Content = panel && CONTENT[panel]
  return (
    <>
      <nav
        data-part="side"
        aria-label={t('panels')}
        className="flex w-14 shrink-0 flex-col items-center gap-1 border-line border-r bg-panel py-2"
      >
        <Tab icon={Boxes} name="nodes" shortcut="nodes" active={panel === 'nodes'} />
        <Tab icon={BookOpen} name="guide" shortcut="guide" active={panel === 'guide'} />
        <Tab icon={History} name="runs" shortcut="runs" active={panel === 'runs'} badge={open} />
        <SideButton
          icon={LayoutTemplate}
          text={t('file.templates.short')}
          onClick={() => openDialog({ name: 'start' })}
        />
        <SideButton icon={BrainCircuit} text={t('models')} onClick={() => openDialog({ name: 'models' })} />
        <span className="flex-1" />
        <SideButton icon={CircleHelp} text={t('help')} shortcut="help" onClick={() => openDialog({ name: 'help' })} />
      </nav>
      {Content && (
        <section
          data-part="panel"
          aria-label={t(`panel.${panel}`)}
          className={`flex ${reading ? 'w-72' : 'w-60'} shrink-0 flex-col border-line border-r bg-panel max-[900px]:absolute max-[900px]:inset-y-0 max-[900px]:left-14 max-[900px]:z-10`}
        >
          <Content />
        </section>
      )}
    </>
  )
}

type TabProps = { icon: LucideIcon; name: Panel; shortcut: ShortcutId; active: boolean; badge?: number }

const Tab = ({ icon, name, shortcut, active, badge }: TabProps) => (
  <SideButton
    icon={icon}
    text={t(`panel.${name}`)}
    shortcut={shortcut}
    pressed={active}
    badge={badge}
    onClick={() => togglePanel(name)}
  />
)

type SideButtonProps = {
  icon: LucideIcon
  text: string
  tip?: string
  shortcut?: ShortcutId
  pressed?: boolean
  badge?: number
  onClick: () => void
}

function SideButton({ icon: Icon, text, tip, shortcut, pressed, badge, onClick }: SideButtonProps) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      data-tip={tip ?? text}
      data-keys={shortcut && keysOf(shortcut)}
      onClick={onClick}
      className={`relative flex w-12 flex-col items-center gap-0.5 rounded-lg py-1.5 text-2xs hover:bg-hover ${pressed ? 'bg-hover text-brand' : 'text-soft'}`}
    >
      <Icon size={18} aria-hidden="true" />
      {text}
      {!!badge && (
        <span className="absolute top-0.5 right-1 rounded-full bg-run px-1 font-semibold text-canvas tabular-nums">
          {badge}
        </span>
      )}
    </button>
  )
}
