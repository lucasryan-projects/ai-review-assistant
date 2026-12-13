import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import PresentationReady from './PresentationReady'

vi.mock('react-dom/client', { spy: true })

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  Reflect.deleteProperty(document, 'fonts')
})

it.each(['true', 'false'])('honors VITE_ENABLE_DEMO_LOGIN=%s after presentation readiness', async login => {
  vi.stubEnv('VITE_PRESENTATION_MODE', 'true')
  vi.stubEnv('VITE_ENABLE_DEMO_LOGIN', login)
  vi.resetModules()
  Object.defineProperty(document, 'fonts', { configurable: true, value: { load: vi.fn(async () => []) } })
  const ready = { total: 1, done: 1, issues: 0 }
  const fetchMock = vi.fn(async (url: string) => {
    if (url === '/api/presentation/status') return Response.json({
      steps: { backend: ready, database: ready }, pages: [], issues: [], running: false,
      cached: 0, elapsed_seconds: 0, peak_memory_mib: 0,
    })
    if (url === '/api/demo/personas') return Response.json({ personas: [] })
    throw new Error(`Unexpected request: ${url}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  const container = document.createElement('div')
  container.id = 'root'
  document.body.appendChild(container)

  try {
    await import('./main')
    expect(await screen.findByRole('heading', { name: 'Presentation readiness' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Welcome back' })).toBeNull()
    const enter = screen.getByRole('button', { name: 'Enter Gallup Again' })
    await waitFor(() => expect(enter).toBeEnabled())
    fireEvent.click(enter)

    if (login === 'true') {
      expect(screen.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
      expect(fetchMock).not.toHaveBeenCalledWith('/api/demo/personas', expect.anything())
      fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    } else {
      expect(screen.queryByRole('heading', { name: 'Welcome back' })).toBeNull()
    }
    expect(await screen.findByText('No configured Active personas are available.')).toBeVisible()
  } finally {
    const root = vi.mocked(createRoot).mock.results[0]?.value
    if (root) await act(async () => root.unmount())
    container.remove()
  }
})

it('keeps the workspace closed after a database failure and enters after retry', async () => {
  Object.defineProperty(document, 'fonts', { configurable: true, value: { load: vi.fn(async () => []) } })
  const ready = { total: 1, done: 1, issues: 0 }
  const status = {
    steps: { backend: ready, database: ready, agent: ready },
    pages: ['governance'], issues: [], running: false, cached: 4, elapsed_seconds: 2, peak_memory_mib: 85,
  }
  const fetchMock = vi.fn(async (url: string) => Response.json(url.endsWith('/retry') ? status : {
    ...status,
    steps: { ...status.steps, database: { ...ready, issues: 1 } },
    issues: ['Database connectivity check failed.'],
    cached: 0,
  }))
  vi.stubGlobal('fetch', fetchMock)

  render(<PresentationReady><h1>Workspace</h1></PresentationReady>)
  const enter = screen.getByRole('button', { name: 'Enter Gallup Again' })
  expect(enter).toBeDisabled()
  expect(screen.queryByRole('heading', { name: 'Workspace' })).toBeNull()

  fireEvent.click(await screen.findByRole('button', { name: 'Retry warm-up' }))
  await waitFor(() => expect(enter).toBeEnabled())
  expect(fetchMock).toHaveBeenCalledWith('/api/presentation/retry', expect.objectContaining({ method: 'POST' }))
  expect(screen.getByText(/4 cached responses/)).toBeVisible()
  fireEvent.click(enter)
  expect(screen.getByRole('heading', { name: 'Workspace' })).toBeVisible()
})
