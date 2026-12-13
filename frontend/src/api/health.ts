import { API_BASE_URL, HEALTH_TIMEOUT_MS } from '../config'

export type HealthService = 'backend' | 'db' | 'llm'
export type HealthStatusValue = 'ok' | 'disabled' | 'unconfigured'

const paths = { backend: '/health', db: '/health/db', llm: '/health/llm' }

export async function getHealth(service: HealthService, signal: AbortSignal): Promise<HealthStatusValue> {
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  let cancel = () => {}

  const interrupted = new Promise<never>((_, reject) => {
    cancel = () => {
      controller.abort()
      reject(new Error('Connection unavailable'))
    }
    signal.addEventListener('abort', cancel, { once: true })
    timer = setTimeout(cancel, service === 'llm' ? 15_000 : HEALTH_TIMEOUT_MS)
    if (signal.aborted) cancel()
  })

  const request = async (): Promise<HealthStatusValue> => {
    const response = await fetch(`${API_BASE_URL}${paths[service]}`, {
      method: service === 'llm' ? 'POST' : 'GET',
      signal: controller.signal,
      headers: { Accept: 'application/json' },
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
    })
    if (response.status !== 200) throw new Error('Connection unavailable')
    const body: unknown = await response.json()
    if (typeof body !== 'object' || body === null || !('status' in body)) {
      throw new Error('Connection unavailable')
    }
    if (body.status === 'ok') return 'ok'
    if (service === 'llm' && (body.status === 'disabled' || body.status === 'unconfigured')) {
      return body.status
    }
    throw new Error('Connection unavailable')
  }

  try {
    return await Promise.race([interrupted, request()])
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', cancel)
  }
}
