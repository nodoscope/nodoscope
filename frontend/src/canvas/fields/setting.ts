import type { Param } from '../../api/contracts.gen'
import { type TextKey, t } from '../../i18n'

const NOTHING: Omit<Param, 'name' | 'label' | 'kind'> = {
  default: null,
  help: '',
  optional: false,
  min: null,
  max: null,
  step: null,
  unit: null,
  slider: false,
  choices: [],
  lines: 1,
  of: null,
  usual: null,
  numbers: false,
  advanced: false,
}

/** Something to set that doesn't belong to a node, for the same fields as in nodes. */
export const setting = (kind: Param['kind'], label: TextKey, more: Partial<Param> = {}): Param => ({
  ...NOTHING,
  name: label,
  label: t(label),
  kind,
  ...more,
})
