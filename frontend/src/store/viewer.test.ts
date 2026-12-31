// @vitest-environment jsdom
import { beforeEach, expect, test } from 'vitest'
import { onlyGroup, toggleGroup, useChoices } from './viewer'

const ALL = ['crop', 'weed', 'soil']
const hidden = () => useChoices.getState().hidden
beforeEach(() => useChoices.setState({ hidden: [] }))

test('a group is shown alone, then another one, and then all of them again', () => {
  onlyGroup('weed', ALL)
  expect(hidden()).toEqual(['crop', 'soil'])
  onlyGroup('soil', ALL) // it was hidden before
  expect(hidden()).toEqual(['crop', 'weed'])
  onlyGroup('soil', ALL)
  expect(hidden()).toEqual([])
})

test('a group is shown alone although some others are hidden already', () => {
  toggleGroup('crop')
  onlyGroup('weed', ALL)
  expect(hidden()).toEqual(['crop', 'soil'])
  toggleGroup('crop')
  onlyGroup('weed', ALL) // it wasn't alone any more
  expect(hidden()).toEqual(['crop', 'soil'])
})
