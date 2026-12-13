import { readFileSync } from 'node:fs'
import { describe,it,expect,vi } from 'vitest'
import { renderDocument } from './employeeDocumentRenderer'
import { adaptDocument, documentText, fieldLabel, safeDocument, trainingSummary } from './employeeDocumentModel'
import type { RecordItem } from './ManagerRecords'
const employee={employee_id:7,display_name:'Zoë García',position_title:'Analyst',department_name:null,employment_status:'Active'}
const record:RecordItem={record_id:'project_tasks:1',category:'tasks',title:'Actual task',status:null,date:null,fields:{description:'<script>alert(1)</script> café – résumé',revision_count:0,flag:false,missing:null}}
describe('authorized document adaptation and shared pagination',()=>{
 it('preserves unknown templates, scalars and source identity; isolates template failure',()=>{
  const doc=adaptDocument({...record,category:'future_permitted_kind'},employee)
  expect(doc.title).toBe('Company Record')
  expect(doc.sections.flatMap(s=>s.fields)).toContainEqual(['Flag','No'])
  expect(doc.sections.flatMap(s=>s.fields)).toContainEqual(['Revision Count','0'])
  expect(doc.sections.flatMap(s=>s.fields)).toContainEqual(['Missing','Not recorded'])
  expect(safeDocument(record,employee,()=>{throw Error('template')})).toMatchObject({sourceId:record.record_id,limitation:expect.stringContaining('generic')})
 })
 it.each(['goals','reviews','self_assessments','training','tasks','future_permitted_kind'])('keeps SQL identity internal in %s, including generic fallback',category=>{
  const row={...record,category,fields:{...record.fields,review_id:23916,project_id:151,employee_id:7}}
  for(const doc of [adaptDocument(row,employee),adaptDocument(row,employee,true),safeDocument(row,employee,()=>{throw Error('template')})]){
   expect(doc.sourceId).toBe(row.record_id)
   const visible=JSON.stringify(doc.sections)
   expect(visible).not.toMatch(/project_tasks:1|review_id|project_id|employee_id|23916|151/)
  }
 })
 it('uses natural labels and only statuses stored in the category fields',()=>{
  const review=adaptDocument({...record,category:'reviews',status:null,fields:{review_id:23916,review_period:'2026-Q3',goal_completion_pct:0,rating_comm:3.8,comments_time_mgmt:null}},employee)
  const fields=review.sections.flatMap(s=>s.fields)
  expect(fields).toContainEqual(['Goal Completion Percentage','0%'])
  expect(fields).toContainEqual(['Communication Rating','3.8'])
  expect(fields).toContainEqual(['Time Management Comments','Not recorded'])
  expect(fields.map(([key])=>key)).not.toContain('Recorded Status')
  expect(fields.map(([key])=>key)).not.toContain('Status')
  expect(fieldLabel('new_completion_pct')).toBe('New Completion Percentage')
  const goal=adaptDocument({...record,category:'goals',fields:{complete_status:'In Progress'}},employee)
  expect(goal.sections.flatMap(s=>s.fields)).toContainEqual(['Completion Status','In Progress'])
 })
 it('omits technical references embedded in prose without replacing other recorded numbers',()=>{
  expect(documentText('Project ID: 151. Task project_tasks:8382. Completed 4 tasks with 100% completion.'))
   .toBe('[Internal reference omitted]. Task [Internal reference omitted]. Completed 4 tasks with 100% completion.')
 })
 it.each(['Not started','In progress','Completed','Withdrawn','Expired',null])('keeps training status semantics for %s',status=>{
  const r={...record,category:'training',status,fields:{estimated_hours:0,completion_date:null}}
  const summary=trainingSummary(r)
  expect(summary).toContain(status??'Status not recorded')
  if(status==='Completed')expect(summary).toContain('Completion date not recorded')
  else if(!['Withdrawn','Expired'].includes(status??''))expect(summary).toContain('0 hours')
 })
 it('distinguishes invalid and missing course estimates',()=>{
  for(const estimated_hours of [null,-1,'2',Number.NaN])expect(trainingSummary({...record,fields:{estimated_hours}})).toContain('unavailable')
 })
 it('creates valid real PDF bytes and complete multi-page text without clipping',async()=>{
  vi.stubGlobal('fetch',vi.fn(async(path:string)=>new Response(readFileSync(`frontend/public${path}`))))
  const short=await renderDocument(adaptDocument(record,employee),new AbortController().signal)
  expect(short.pages).toHaveLength(1)
  expect(short.pages[0].find(line=>line.text==='Gallup Again')?.font).toBe('display')
  expect(short.pages[0].find(line=>line.text==='Company Record')?.font).toBe('display')
  expect(short.pages[0].find(line=>line.text==='Revision Count')?.font).toBe('semibold')
  expect(short.pages.flat().some(line=>line.text.includes(record.record_id))).toBe(false)
  const long={...record,fields:{description:Array.from({length:250},(_,i)=>`Line ${i}: Unicode café and untrusted <b>text</b>.`).join('\n')}}
  const rendered=await renderDocument(adaptDocument(long,employee),new AbortController().signal)
  expect(rendered.pages.length).toBeGreaterThan(4)
  const lines=rendered.pages.flat()
  expect(lines.some(l=>l.text.includes('Line 249:'))).toBe(true)
  expect(lines.every(l=>l.y<=748 && l.y>=43)).toBe(true)
  const blob=rendered.pdf()
  expect(blob.type).toBe('application/pdf')
  const bytes=await new Promise<ArrayBuffer>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result as ArrayBuffer);reader.onerror=reject;reader.readAsArrayBuffer(blob)});const text=new TextDecoder().decode(bytes)
  expect(text.startsWith('%PDF-')).toBe(true)
  expect(text).toContain(`/Count ${rendered.pages.length}`)
  expect(text).not.toContain(record.record_id)
  expect(text).not.toContain('/Subject')
 })
})
