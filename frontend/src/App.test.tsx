// @vitest-environment jsdom
import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { App } from './App'

test('an empty canvas says what to do', () => {
  render(<App />)
  expect(screen.getByRole('heading', { name: 'This canvas is empty' })).toBeTruthy()
})
