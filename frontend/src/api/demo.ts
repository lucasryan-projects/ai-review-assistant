import { API_BASE_URL } from '../config'

export interface Employee {
  employee_id: number; display_name: string; position_title: string
  department_name: string | null; team_name?: string | null; employment_status: string
}
export interface Persona { employee_id: number; display_name: string; role: 'manager' | 'employee' | 'hr_admin' }
export interface Catalog { demo: true; personas: Persona[]; assistant_mode: 'simulated' | 'openai'; orchestration_alpha?: boolean }
export interface Current { persona: Persona; employee: Employee }
export interface ReportPage { reports: Employee[]; next_after_employee_id: number | null }
export interface Metric { total: number; completed: number; denominator: number; completion_pct: number | null; statuses: Record<string, number>; definition: string }
export interface Source { record_id: string; record_type: string; label: string; status: string; date: string | null; date_label: string }
export interface Dashboard { employee: Employee; team_name: string | null; hire_date: string; role_start_date: string; as_of: string; tasks: Metric; training: Metric; sources: Source[]; data_gaps: string[] }
export interface Answer { answer: string; suggested_approach: string[]; strengths_to_acknowledge: string[]; data_gaps: string[]; sources: Source[]; mode: 'simulated' | 'openai'; scope_note: string }
export const STARTER = 'Summarize recorded task and training progress.'

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message) }
}
interface RequestOptions<T> {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'
  headers?: Record<string, string>
  body?: object
  timeoutMs?: number
  read?: (response: Response) => Promise<T>
}

export async function demoRequest<T>(path: string, actor: number | null, signal: AbortSignal, question?: string, onResponse?: () => void, conversationOptions?: {q12_context: boolean}, options: RequestOptions<T> = {}): Promise<T> {
  const timeoutMs = options.timeoutMs ?? (question === undefined ? 8_000 : path.endsWith('/conversation') ? 105_000 : 35_000)
  const deadline = AbortSignal.timeout(timeoutMs)
  const combined = AbortSignal.any([signal, deadline])
  try {
    const body = question === undefined ? options.body : { question, ...conversationOptions }
    const response = await fetch(`${API_BASE_URL}${path}`, {
      signal: combined, cache: 'no-store', credentials: 'omit', redirect: 'error',
      method: options.method ?? (question === undefined ? 'GET' : 'POST'),
      headers: { ...options.headers, ...(actor !== null ? { 'X-Demo-Employee-Id': String(actor) } : {}), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    })
    onResponse?.()
    if (!response.ok) {
      const data = await response.json().catch(() => null)
      throw new ApiError(response.status, data?.detail?.code || 'unavailable', data?.detail?.message || 'The request could not be completed.')
    }
    return options.read ? await options.read(response) : await response.json() as T
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError(503, 'connection_unavailable', 'The application could not be reached. Check the connection and retry.')
  }
}

export interface TeamFinding {
  state: 'available' | 'no_pattern' | 'insufficient'
  item: string | null
  supporting_item: string | null
  metric_id: string | null
  units: string | null
  wave_dates: [string, string][]
  value: number | null
  label: string | null
  narrative: string | null
  periods: string[]
  reference: string | null
  evidence_level: 'descriptive' | 'preliminary' | null
}

export interface PreparedTeamSet {
  group_id: number
  survey_id: number
  method: 'model' | 'rules'
  version: string
  guidance_version: string
  strengths: TeamFinding
  focus: TeamFinding
  watch: TeamFinding
}

export function getTeamInsights(actor: number, group: number, survey: number, signal: AbortSignal) {
  return demoRequest<PreparedTeamSet | null>(`/manager/engagement/${group}/${survey}/insights`, actor, signal)
}
