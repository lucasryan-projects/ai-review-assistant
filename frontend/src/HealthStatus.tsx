import { useEffect, useState } from 'react'
import { getHealth, type HealthService, type HealthStatusValue } from './api/health'

const names = { backend: 'Backend', db: 'Database', llm: 'LLM' }

export function ConnectionRow({ service }: { service: HealthService }) {
  const [attempt, setAttempt] = useState(0)
  const [status, setStatus] = useState<HealthStatusValue | 'loading' | 'unavailable'>('loading')
  const name = names[service]

  useEffect(() => {
    const controller = new AbortController()
    void getHealth(service, controller.signal).then(
      result => { if (!controller.signal.aborted) setStatus(result) },
      () => { if (!controller.signal.aborted) setStatus('unavailable') },
    )
    return () => controller.abort()
  }, [attempt, service])

  const messages = {
    loading: `Checking ${name === 'LLM' ? name : name.toLowerCase()}…`,
    ok: `${name} reachable`,
    unavailable: `${name} unavailable`,
    disabled: 'LLM disabled (simulated mode)',
    unconfigured: 'LLM configuration required',
  }
  return <div className="connection-row">
    <p role="status" className={`connection ${status}`}>{messages[status]}</p>
    <button type="button" aria-label={`Retry ${name} connection`} disabled={status === 'loading'}
      onClick={() => { setStatus('loading'); setAttempt(current => current + 1) }}>Retry</button>
  </div>
}

export default function HealthStatus() {
  const [opened, setOpened] = useState(false)
  return <details className="health-menu" onToggle={event => {
    if (event.currentTarget.open) setOpened(true)
  }}>
    <summary>Connection status</summary>
    {opened && <div className="health-status">
      <ConnectionRow service="backend" />
      <ConnectionRow service="db" />
      <ConnectionRow service="llm" />
    </div>}
  </details>
}
