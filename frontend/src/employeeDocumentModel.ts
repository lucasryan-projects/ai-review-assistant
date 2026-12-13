import type { RecordItem } from './ManagerRecords'
import type { Employee } from './api/demo'

export interface DocumentSection { title: string; fields: [string, string][] }
/** Canonical source identity is internal: never include it in document text or PDF metadata. */
export interface EmployeeDocument { sourceId: string; category: string; title: string; employee: string; sections: DocumentSection[]; limitation?: string }
const FIELD_LABELS: Record<string, string> = {
  goal_description: 'Goal Description', complete_status: 'Completion Status', complete_desc: 'Completion Description',
  task_status: 'Task Status', complete_date: 'Completion Date', revision_count: 'Revision Count',
  rating_overall: 'Overall Rating', comments_overall: 'Overall Comments',
  rating_work_quality: 'Work Quality Rating', comments_work_quality: 'Work Quality Comments',
  rating_time_mgmt: 'Time Management Rating', comments_time_mgmt: 'Time Management Comments',
  rating_comm: 'Communication Rating', comments_comm: 'Communication Comments',
  rating_adapt: 'Adaptability Rating', comments_adapt: 'Adaptability Comments',
  task_completion_pct: 'Task Completion Percentage', goal_completion_pct: 'Goal Completion Percentage',
  is_mandatory: 'Mandatory Training', estimated_hours: 'Estimated Course Hours', actual_hours: 'Actual Hours',
  certification_expiry: 'Certification Expiration Date',
}
const WORDS: Record<string, string> = { pct: 'Percentage', mgmt: 'Management', comm: 'Communication', adapt: 'Adaptability', desc: 'Description' }
export const fieldLabel = (key: string) => FIELD_LABELS[key] ?? key.split(/[_\s]+/).map(word=>WORDS[word] ?? word.replace(/^./,x=>x.toUpperCase())).join(' ')
const isInternalId = (key: string) => /(^id$|_ids?$)/i.test(key)
/** Suppress technical references embedded in synthetic prose as well as ID columns. */
export function documentText(text: string): string {
  return text
    .replace(/\b(?:employee_goals|performance_reviews|self_assessments|employee_training|project_tasks|projects|employees):\d+\b/g, '[Internal reference omitted]')
    .replace(/\b(?:employee|goal|task|project|review|assessment|training|reviewer)[ _]id\s*:\s*\d+\b/gi, '[Internal reference omitted]')
}
export function documentValue(key: string, value: unknown): string {
  if (value == null) return 'Not recorded'
  if (typeof value === 'string' && /date$|expiry$/.test(key) && /^\d{4}-\d{2}-\d{2}/.test(value)) return value.slice(0,10)
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  return documentText(`${value}${typeof value === 'number' && key.endsWith('_pct') ? '%' : ''}`)
}
export function trainingSummary(r: RecordItem): string {
  if (r.status === 'Completed') return `Completed · ${r.fields.completion_date ? String(r.fields.completion_date).slice(0,10) : 'Completion date not recorded'}`
  if (r.status === 'Withdrawn' || r.status === 'Expired') return `${r.status} · No active assignment or completion confirmation implied`
  const hours = r.fields.estimated_hours
  return `${r.status ?? 'Status not recorded'} · Total course estimate: ${typeof hours === 'number' && Number.isFinite(hours) && hours >= 0 ? `${hours} hours` : 'unavailable'}`
}
const templates: Record<string, { title: string; groups: [string, string[]][] }> = {
  goals: {title:'Goals and Progress',groups:[['Goal', ['goal_description']],['Recorded Plan', ['start_date','end_date','complete_status']],['Completion Context',['complete_desc']]]},
  reviews: {title:'Performance Review',groups:[['Review Context',['review_period','rating_overall','task_completion_pct','goal_completion_pct']],['Overall Comments',['comments_overall']],['Work Quality',['rating_work_quality','comments_work_quality']],['Time Management',['rating_time_mgmt','comments_time_mgmt']],['Communication',['rating_comm','comments_comm']],['Adaptability',['rating_adapt','comments_adapt']],['Development Areas',['development_areas']]]},
  self_assessments: {title:'Self Assessment',groups:[['Submission',['review_period','submission_date']],...['major_accomplishments','challenges_encountered','goal_reflections','skills_developed','areas_for_improvement','career_interests','requested_support'].map(k=>[fieldLabel(k),[k]] as [string,string[]])]},
  training: {title:'Training Record',groups:[['Program',['program_name','program_category','training_type','provider','is_mandatory']],['Recorded Dates and Status',['completion_status','assigned_date','start_date','due_date','completion_date']],['Hours and Assessment',['estimated_hours','actual_hours','assessment_score']],['Certification',['certification_awarded','certification_expiry']],['Employee Feedback',['employee_feedback']]]},
}
export function adaptDocument(r: RecordItem, employee: Employee, generic = false): EmployeeDocument {
  const template = generic ? undefined : templates[r.category]
  const used = new Set(template?.groups.flatMap(([,keys])=>keys) ?? [])
  const visibleKeys = Object.keys(r.fields).filter(key=>!isInternalId(key))
  const remaining = visibleKeys.filter(key=>!used.has(key))
  const groups: [string,string[]][] = template ? [...template.groups, ...(remaining.length ? [['Additional Details',remaining] as [string,string[]]] : [])] : [['Recorded Details',visibleKeys]]
  return {sourceId:r.record_id,category:r.category,title:template?.title ?? 'Company Record',employee:documentText(`${employee.display_name} | ${employee.position_title}`),sections:[
    {title:'Document Details',fields:[['Document',documentText(r.title)]]},
    ...(r.category==='training' ? [{title:'Training Summary',fields:[['Recorded Context',documentText(trainingSummary(r))] as [string,string]]}] : []),
    ...groups.map(([title,keys])=>({title,fields:keys.map(key=>[fieldLabel(key),documentValue(key,r.fields[key])] as [string,string])})),
    ...(r.category==='goals' ? [{title:'Record Limitations',fields:[['Dates','Goal dates are planned dates, not confirmed achievement dates.'] as [string,string]]}] : []),
    ...(r.category==='training' ? [{title:'Record Limitations',fields:[['Credential','Generated record, not a third-party certificate. Estimated hours cover the whole course, not time remaining.'] as [string,string]]}] : []),
  ]}
}
export function safeDocument(r: RecordItem, employee: Employee, populate = adaptDocument): EmployeeDocument {
  try { return populate(r,employee) }
  catch { return {...adaptDocument(r,employee,true),limitation:'Specialized template unavailable. Showing the same authorized details in a generic document.'} }
}
