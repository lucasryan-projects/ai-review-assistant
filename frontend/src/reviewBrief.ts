import type { AIAnswer } from './ManagerRecords'

const evidenceMonths = ['January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December']
const evidenceMonthAbbreviations = evidenceMonths.map(month => month.slice(0, 3))
const namedEvidenceDate = new RegExp(
  `\\b(${[...evidenceMonths, ...evidenceMonthAbbreviations].join('|')})\\.?[ \\t]+(\\d{1,2}),?[ \\t]+(\\d{4})\\b`, 'gi',
)

export function formatEvidenceDates(text: string) {
  return text
    .replace(/\b(\d{4})-(\d{2})-(\d{2})(?:[Tt ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:[Zz]|[+-]\d{2}(?::?\d{2})?)?)?\b/g, '$2-$3-$1')
    .replace(namedEvidenceDate, (_, name: string, day: string, year: string) => {
      const month = evidenceMonthAbbreviations.findIndex(value => value.toLowerCase() === name.slice(0, 3).toLowerCase()) + 1
      return `${String(month).padStart(2, '0')}-${day.padStart(2, '0')}-${year}`
    })
}

export interface Selection { turn_id: string; candidate_id: string }
export interface Candidate extends Selection {
  type: string
  original_text: string
  intended_section?: string | null
  sources: { record_id: string; label: string; period?: string | null; coverage_role: string
    locator?: {field: string; start: number; end: number} | null }[]
  claim_scope: { level: string; period: string; coverage_notes?: string | null; group_name?: string | null; group_type?: string | null; wave?: string | null }
}
export interface Handles { review_session_id: string; brief_id: string }
export interface DrawerBrief extends Handles {
  employee_id: number
  period: {year: number}
  state: 'draft' | 'approved'
  evidence: (Selection & {entry_id: string})[]
}
export type BriefResume = DrawerBrief | 'revalidate' | null
export const reviewBriefReadTimeoutMs = 20_000
export interface Transcript {
  history: {question: string; answer: AIAnswer}[]
}
export interface PeriodSession extends Transcript {
  unavailableCandidates?: WeakSet<Candidate>
  brief?: {handles: Handles; year: number}
}
export function createReviewWorkspace() {
  return {secret: Array.from(crypto.getRandomValues(new Uint8Array(32)), n => n.toString(16).padStart(2, '0')).join(''),
    reports: new Map<number, PeriodSession>()}
}
export type ReviewWorkspace = ReturnType<typeof createReviewWorkspace>
export interface BriefDestination extends Handles { actorId: number; employeeId: number; year: number; workspace: string }
export interface Collection {
  brief: DrawerBrief
  headers?: Record<string, string>
  unavailableCandidates?: WeakSet<Candidate>
  pending: boolean
  toggle: (candidate: Candidate) => void
}
export function collected(brief: DrawerBrief, item: Selection) {
  return brief.evidence.find(entry => entry.turn_id === item.turn_id && entry.candidate_id === item.candidate_id)
}

export type SectionKey = 'strengths' | 'development' | 'engagement' | 'discussion' | 'goals'
export type SourceReference = Required<Candidate['sources'][number]> & {
  category: string
  coverage_role: 'sample' | 'contributing'
}
export interface OverviewMetric {
  key: string
  definition: string
  value: number | string | null
  unit: string
  as_of: string
  coverage: Record<string, unknown>
  scope: number
  sources: SourceReference[]
  missing_reason: string | null
  numerator: number | null
  denominator: number | null
  exclusions: Record<string, number> | null
  comparator: {value: number | string; period: string; sources: SourceReference[]} | null
}
export interface BriefEntry extends Candidate {
  entry_id: string
  type: 'performance_finding' | 'supporting_observation' | 'engagement_insight' | 'discussion_question' | 'proposed_action'
  subtype: string | null
  origin: 'ai'
  display_text: string
  duplicate_key: [string, string]
  added_at: string
  result_ids: string[]
  intended_section: SectionKey | null
  sources: SourceReference[]
  claim_scope: Required<Candidate['claim_scope']> & {
    level: 'employee' | 'group' | 'suggestion'
    employee_id: number | null
    group_id: number | null
    survey_id: number | null
  }
}
export type BlockType = 'paragraph' | 'heading' | 'bullet'
export interface BriefBlock {block_id: string; origin: 'manager'; type: BlockType; display_text: string}
export interface ReviewBrief extends DrawerBrief {
  manager_id: number
  employee_label: string
  period: {year: number; start: string; end: string}
  created_at: string
  updated_at: string
  approved_at: string | null
  overview: {origin: 'deterministic'; original_text: string; display_text: string; template_version: string; as_of: string; metrics: OverviewMetric[]}
  sections: {key: SectionKey; title: string; blocks: BriefBlock[]}[]
  evidence: BriefEntry[]
}
