import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

// jsdom does not implement native dialog methods; browser smoke checks cover
// the platform focus trap and Escape behavior.
if (typeof HTMLDialogElement !== 'undefined') HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
if (typeof HTMLDialogElement !== 'undefined') HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
