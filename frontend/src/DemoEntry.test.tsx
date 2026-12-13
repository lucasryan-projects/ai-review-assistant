import { act, fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { DemoLogin } from './DemoEntry'

function mockAnimation(element: HTMLElement) {
  let finish!: () => void
  const finished = new Promise<void>(resolve => { finish = resolve })
  element.animate = vi.fn().mockReturnValue({finished})
  return finish
}

it('finishes the login animation before entering the workspace', async () => {
  const onSignIn = vi.fn()
  render(<DemoLogin onSignIn={onSignIn}/>)
  fireEvent.change(screen.getByLabelText('Username'), {target: {value: 'arbitrary user'}})
  fireEvent.change(screen.getByLabelText('Password'), {target: {value: 'demo input'}})
  vi.stubGlobal('matchMedia', () => ({matches: false}))
  const card = screen.getByRole('heading', {name: 'Welcome back'}).closest('section')!
  const finishFlip = mockAnimation(card)
  fireEvent.click(screen.getByRole('button', {name: 'Sign in'}))
  expect(card.animate).toHaveBeenCalledOnce()
  expect(onSignIn).not.toHaveBeenCalled()
  await act(async () => finishFlip())
  expect(onSignIn).toHaveBeenCalledOnce()
})
