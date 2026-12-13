// Display contract for orchestration.v1. Values belong to the backend services.
export interface GuidanceProvenance {
  status: 'available' | 'partial' | 'unavailable' | 'omitted'
  knowledge_version: string; schema_version: string
  entries: string[]; limitations: string[]; omitted_detail: boolean
}
export interface SourceRecord {
  record_id: string; category: string; title: string; status: string | null; date: string | null
  fields: Record<string, string | number | boolean | null>
}
export interface AnswerComponent {
  kind: 'records' | 'passages' | 'employee_metric' | 'review_comparison' | 'q12_records' | 'q12_change' | 'mixed' | 'limitation'
  text: string; result_ids: string[]; source_ids: string[]
}
export interface AnswerSection { text: string; citations: string[]; result_ids?: string[] }
interface Metadata {
  status: string; definition_id: string | null; source_mapping: [string, string][]
  gap?: string | null; window?: string | null
}
export interface StatusMetric {
  total: number; completed: number; denominator: number; excluded: number; unknown: number
  completion_pct: number | null; definition: string; gaps: string[]; statuses: [string | null, number][]
}
export interface ReviewMetric {
  subject_total: number; subject_valid: number; subject_null: number; subject_mean: number | null
  eligible_peers: number; contributing_peers: number; peer_total: number; peer_valid: number; peer_null: number
  peer_mean: number | null; peer_median: number | null; peer_min: number | null; peer_max: number | null
  peer_population_stddev: number | null; delta_rating_points: number | null; gaps: string[]
}
export interface Q12Record {
  reference: {survey_id: number; group_id: number; question_id: string}
  group_name: string; group_type: string; reporting_period: string; start_date: string; end_date: string
  question_text: string; mean_score: number | null; top_box_pct: number | null; benchmark_pct: number | null
  eligible_employees: number; respondent_count: number; response_count: number | null
  score_counts: (number | null)[]; is_suppressed: boolean; gaps: string[]
}
interface SurveyChange {
  earlier: Q12Record; later: Q12Record; mean_delta_rating_points: number | null
  top_box_delta_percentage_points: number | null; gaps: string[]
}
interface TeamMetadata extends Metadata {
  cohort: string | null; weighting: string | null; rounding: string
  subject_sample_truncated: boolean; peer_sample_truncated: boolean; results_truncated: boolean
}
export type ResultPayload =
  | {kind: 'records'; records: SourceRecord[]}
  | {kind: 'passages'; records: SourceRecord[]; categories: unknown[]}
  | {kind: 'employee_metric'; unit: 'percent'; result: Metadata & {metric: StatusMetric | null; sample_truncated: boolean}}
  | {kind: 'review_comparison'; unit: 'rating_points'; result: TeamMetadata & {review: ReviewMetric | null}}
  | {kind: 'q12_records' | 'q12_change'; mean_unit: 'rating_points'; percentage_unit: 'percentage_points'; result: TeamMetadata & {q12: Q12Record[]; change: SurveyChange | null}}
export interface OrchestrationResult {
  result_id: string; tool: string; operation: string; selection: Record<string, unknown>
  outcome: string; coverage: string; gaps: string[]; source_ids: string[]; payload: ResultPayload
}

const labels: Record<string, string> = {
  task_completion: 'Task completion', goal_status_completion: 'Goal status completion', training_completion: 'Training completion',
  communication: 'Communication', work_quality: 'Work quality', time_management: 'Time management', adaptability: 'Adaptability', overall: 'Overall',
  project_tasks: 'Task record', performance_reviews: 'Performance review', self_assessments: 'Self-assessment', feedback_survey_data: 'Feedback', manager_notes: 'Manager note',
  employee_goals: 'Goal record', employee_training: 'Training record', q12_results: 'Q12 group result',
  task_evidence: 'Recent task records', text_sql: 'Selected task records', evidence_search: 'Written evidence',
  discover: 'Available survey selections', retrieve: 'Recorded group results', compare: 'Survey comparison',
  complete_population: 'Full authorized population', complete_selection: 'Returned survey selection', complete: 'Returned selection',
  partial: 'Limited coverage', empty: 'No matching records returned', no_evidence: 'No usable evidence returned',
  success: 'Retrieved', unsupported: 'Not supported', unavailable: 'Unavailable', invalid: 'Could not complete', denied: 'Unavailable in this scope',
}
export const displayLabel = (key: string) => labels[key] ?? 'Recorded result'
const notices: Record<string, string> = {
  current_membership_selects_historical_records: 'Historical ratings are selected using current team membership.',
  samples_are_illustrative: 'Source samples illustrate the calculation; they are not its full population.',
  different_review_coverage_possible: 'Review coverage may differ between employees.',
  exact_source_label_not_calendar_interval: 'The review period is an exact recorded label, not a calendar interval.',
  unavailable_team_mapping: 'No team mapping is available for this comparison.',
  no_authorized_peers: 'No authorized teammates are available for comparison.',
  no_contributing_peers: 'No authorized teammates have recorded ratings for this selection.',
  single_peer_coverage: 'The peer comparison includes only one contributing teammate.',
  subject_has_no_review_rows: 'No reviews were returned for the selected employee.',
  subject_ratings_all_null: 'The selected employee’s reviews have no recorded ratings.',
  group_context_not_individual_response: 'These survey results describe a group, not an individual employee.',
  synthetic_benchmark: 'Any benchmark shown is synthetic.',
  incomplete_distribution: 'Some item response counts are missing.',
  inconsistent_distribution: 'Recorded item counts do not match the item response total.',
  inconsistent_survey_counts: 'Recorded survey respondent and eligible counts are inconsistent.',
  invalid_survey_interval: 'The recorded survey dates do not form a valid interval.',
  metadata_truncated: 'Some survey labels or descriptions were shortened.',
  two_recorded_snapshots_not_continuous_trend_or_stable_panel: 'This compares two recorded snapshots, not a continuous trend or the same set of respondents.',
  missing_mean_score_endpoint: 'A mean score is missing at one or both endpoints; its change is unavailable.',
  missing_top_box_pct_endpoint: 'A top-box percentage is missing at one or both endpoints; its change is unavailable.',
  missing_comparison_record: 'A survey endpoint is missing; the requested change is unavailable.',
  unsupported_survey_intervals: 'The survey intervals cannot support the requested change comparison.',
  no_recorded_results: 'No accessible survey results were returned for this selection.',
  budget_exhausted: 'The request reached its execution limit before this part could finish.',
  population_budget_exceeded: 'The review population exceeded this request’s limit; no comparison was calculated.',
  comparison_budget_exceeded: 'The survey comparison exceeded this request’s limit.',
  database_unavailable: 'The records service was unavailable.', data_contract_failure: 'The returned data could not be validated.',
  unsupported_metric_or_window: 'This metric or time window is not supported.',
  no_matching_evidence: 'No matching evidence was returned by this bounded search.',
}
export const keywordSearchNotice = 'Written evidence comes from a limited keyword search, not an exhaustive review.'
export function readableNotice(text: string): string {
  if (notices[text]) return notices[text]
  if (/^[a-z][a-z0-9_]*_[a-z0-9_]+$/.test(text)) return 'An additional data limitation applies; see technical details.'
  if (/^(task_evidence|text_sql|evidence_search):/.test(text)) return 'This retrieval did not succeed; that does not mean there are no records.'
  if (text.startsWith('Narrative search uses lexical')) return keywordSearchNotice
  return text
}
export const unique = (items: string[]) => [...new Set(items)]
export const numberText = (v: number | null, digits = 2) => v == null ? 'Not recorded' : v.toLocaleString('en-US', {maximumFractionDigits: digits})
export const percentText = (v: number | null) => v == null ? 'Not available' : `${numberText(v)}%`
export const deltaText = (v: number | null, unit: string) => v == null ? 'Change unavailable' : `${v > 0 ? '+' : ''}${numberText(v)} ${unit}`
// Keep source calendar dates as recorded, without a browser timezone shift.
export const dateText = (v: string | null) => v == null ? 'Date not recorded' : v.slice(0, 10)
export function sourceLabel(r: SourceRecord) {
  if (typeof r.fields.snippet === 'string') return passageLabel(r)
  return `${displayLabel(r.category)} · ${r.title} · ${r.fields.review_period ?? r.fields.reporting_period ?? dateText(r.date)}`
}
export function passageLabel(r: SourceRecord) {
  const period = r.fields.review_period || r.fields.feedback_period
  const recorded = r.fields.submission_date || r.fields.survey_date || r.fields.recorded_date || r.fields.observed_date || r.date
  return `${displayLabel(r.category)} (${period || (recorded ? dateText(String(recorded)) : 'date not recorded')})`
}
export function resultTitle(r: OrchestrationResult) {
  return r.payload.kind === 'review_comparison' ? `${displayLabel(r.operation)} ratings` : displayLabel(r.operation)
}
