import { useEffect, useState, type ReactNode } from 'react'
import BrandMark from './BrandMark'
import { API_BASE_URL } from './config'
import { warmDocumentResources } from './employeeDocumentRenderer'
import { warmBenchmarkDashboard } from './ModelPerformance'
import { theme } from '../config/theme'
import './PresentationReady.css'

const labels: Record<string, string> = {
  backend: 'Backend connection',
  database: 'Database connection',
  agent: 'Live assistant setup and knowledge',
  manifest: 'Presentation manifest',
  personas: 'Demo personas',
  employee_overview: 'Employee overview and review history',
  team_overview: 'Team coverage and Q12 analytics',
  records: 'Records & Documents',
  contextual_insights: 'Saved insights and conversation starters',
  governance: 'AI Governance benchmark',
  assets: 'Page bundle and fonts',
  document_assets: 'Document viewer resources',
}
type Step = { total: number; done: number; issues: number }
type Status = {
  steps: Record<string, Step>
  issues: string[]
  pages: string[]
  cached: number
  running: boolean
  elapsed_seconds: number
  peak_memory_mib: number
}

const waiting = { total: 1, done: 0, issues: 0 }

async function requestStatus(signal: AbortSignal, retry = false): Promise<Status> {
  const response = await fetch(API_BASE_URL + (retry ? '/presentation/retry' : '/presentation/status'), {
    method: retry ? 'POST' : 'GET', cache: 'no-store', credentials: 'omit',
    signal: AbortSignal.any([signal, AbortSignal.timeout(5_000)]),
  })
  if (!response.ok) throw new Error('Presentation status is unavailable.')
  return response.json()
}

function usePresentationStatus() {
  const [status, setStatus] = useState<Status>()
  const [connectionError, setConnectionError] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll(retry: boolean) {
      try {
        const value = await requestStatus(controller.signal, retry)
        if (controller.signal.aborted) return
        setStatus(value)
        setConnectionError(false)
        if (value.running) timer = setTimeout(() => void poll(false), 350)
      } catch {
        if (!controller.signal.aborted) setConnectionError(true)
      }
    }
    // Deferring the first request also lets Strict Mode discard its trial effect.
    timer = setTimeout(() => void poll(attempt > 0), 0)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [attempt])

  function retry() {
    setStatus(undefined)
    setConnectionError(false)
    setAttempt(current => current + 1)
  }

  return { status, connectionError, retry, attempt }
}

export default function PresentationReady({ children }: { children: ReactNode }) {
  const [entered, setEntered] = useState(false)
  return entered ? children : <ReadinessScreen onEnter={() => setEntered(true)} />
}

function ReadinessScreen({ onEnter }: { onEnter: () => void }) {
  const { status, connectionError, retry, attempt } = usePresentationStatus()
  const [assets, setAssets] = useState<Record<string, Step>>({})
  const [assetIssues, setAssetIssues] = useState<string[]>([])
  const pages = status?.pages.join(',') ?? ''

  useEffect(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)])
    const interruption = new Promise<never>((_, reject) => {
      signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    })
    function warm(key: string, load: () => unknown, issue: string) {
      setAssets(previous => ({ ...previous, [key]: waiting }))
      void Promise.race([Promise.resolve().then(load), interruption]).then(() => {
        if (!controller.signal.aborted) setAssets(previous => ({ ...previous, [key]: { ...waiting, done: 1 } }))
      }).catch(() => {
        if (controller.signal.aborted) return
        setAssets(previous => ({ ...previous, [key]: { ...waiting, done: 1, issues: 1 } }))
        setAssetIssues(previous => [...previous, issue])
      })
    }
    setAssets({})
    setAssetIssues([])
    warm('assets', () => Promise.all([
      document.fonts.load('400 16px Inter'), document.fonts.load('600 24px "Inter Tight"'),
    ]), 'The application fonts could not be preloaded.')
    if (pages.split(',').includes('records')) {
      warm('document_assets', () => warmDocumentResources(signal), 'The document viewer fonts or PDF library could not be preloaded.')
    }
    if (pages.split(',').includes('governance')) {
      warm('governance', () => {
        if (!warmBenchmarkDashboard()) throw new Error('Benchmark unavailable.')
      }, 'The reviewed AI Governance benchmark snapshot is unavailable.')
    }
    return () => controller.abort()
  }, [attempt, pages])

  const expectedAssets = ['assets', ...pages.split(',').flatMap(page =>
    page === 'records' ? ['document_assets'] : page === 'governance' ? ['governance'] : [])]
  const assetSteps = Object.fromEntries(expectedAssets.map(key => [key, assets[key] ?? waiting]))
  const steps = { ...(status?.steps ?? { backend: waiting, database: waiting, agent: waiting }), ...assetSteps }
  const totals = Object.values(steps).reduce((sum, step) => ({
    done: sum.done + step.done, total: sum.total + step.total,
  }), { done: 0, total: 0 })
  const finished = Boolean(status && !status.running && totals.done === totals.total)
  const canEnter = finished && !connectionError && !steps.backend?.issues && !steps.database?.issues
  const issues = [...(status?.issues ?? []), ...assetIssues]
  return <main className="entry-login">
    <section className="entry-card presentation-card" aria-labelledby="presentation-title">
      <div className="entry-brand"><BrandMark />{theme.brand.name}</div>
      <h1 id="presentation-title">Presentation readiness</h1>
      <div className="presentation-progress">
        <label htmlFor="presentation-progress">Preparation progress</label>
        <span>{Math.floor(totals.done / totals.total * 100)}%</span>
        <progress id="presentation-progress" value={totals.done} max={totals.total} />
      </div>
      <ul className="presentation-steps">
        {Object.entries(steps).map(([key, step]) => <li key={key}>
          <span>{labels[key]}</span>
          <span className={step.issues ? 'presentation-warning' : undefined}>
            {step.done < step.total ? `${step.done} / ${step.total} prepared`
              : step.issues ? `${step.issues} ${step.issues === 1 ? 'issue' : 'issues'}` : 'Ready'}
          </span>
        </li>)}
      </ul>
      {status && <p className="presentation-diagnostics">
        {status.cached} cached responses · {status.elapsed_seconds}s backend warm-up · {status.peak_memory_mib} MiB peak backend memory
      </p>}
      {connectionError && <p role="alert">The readiness service could not be reached.</p>}
      {issues.length > 0 && <details className="presentation-issues"><summary>Initialization details ({issues.length})</summary>
        <ul>{issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul>
      </details>}
      <div className="presentation-actions">
        {(finished || connectionError) && <button type="button" onClick={retry}>Retry warm-up</button>}
        <button className="primary" type="button" disabled={!canEnter} onClick={onEnter}>Enter Gallup Again</button>
      </div>
    </section>
  </main>
}
