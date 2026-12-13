import {fireEvent, render, screen, within} from '@testing-library/react'
import {describe, expect, it} from 'vitest'
import {OrchestrationResults} from './OrchestrationResults'
import type {AnswerComponent, OrchestrationResult, Q12Record, SourceRecord, StatusMetric} from './orchestration'
import {deltaText, sourceLabel} from './orchestration'

const source: SourceRecord = {record_id:'project_tasks:7', category:'project_tasks', title:'Deliver proposal', date:null, status:'Suspended', fields:{status:'Suspended'}}
const metric: StatusMetric = {total:8, completed:5, denominator:6, excluded:1, unknown:1, completion_pct:83.3, definition:'Completed goals divided by goals with eligible recorded status.', gaps:[], statuses:[['Complete',5]]}
const metadata = {status:'success', definition_id:'definition:v1', source_mapping:[] as [string,string][], cohort:'authorized cohort', window:'all_time', weighting:'equal_employee_means', rounding:'two_decimals', subject_sample_truncated:false, peer_sample_truncated:false, results_truncated:false}
function employee(id='one', value=metric): OrchestrationResult {
  return {result_id:id, tool:'employee_analytics', operation:'goal_status_completion', selection:{}, outcome:'success', coverage:'complete_population', gaps:[], source_ids:[], payload:{kind:'employee_metric', unit:'percent', result:{...metadata, metric:value, sample_truncated:false}}}
}
function part(ids: string[], text='Here is the recorded context.', sources: string[]=[]): AnswerComponent {
  return {kind:'mixed', text, result_ids:ids, source_ids:sources}
}
function row(survey=1): Q12Record {
  return {reference:{survey_id:survey, group_id:1, question_id:'Q01'}, group_name:'Company group', group_type:'Company', reporting_period:`Wave ${survey}`, start_date:`202${survey}-01-01`, end_date:`202${survey}-01-31`, question_text:'Recorded item', mean_score:survey===1?4.06:4.12, top_box_pct:survey===1?32.54:34.23, benchmark_pct:50, eligible_employees:3, respondent_count:2, response_count:1, score_counts:[null,0,0,0,1], is_suppressed:true, gaps:['incomplete_distribution','synthetic_benchmark']}
}
function survey(kind:'q12_records'|'q12_change'='q12_change', operation='compare'): OrchestrationResult {
  return {result_id:'survey', tool:'q12_results', operation, selection:{operation}, outcome:'success', coverage:'complete_selection', gaps:[], source_ids:[], payload:{kind, mean_unit:'rating_points', percentage_unit:'percentage_points', result:{...metadata, q12:[row(1),row(2)], change:kind==='q12_change'?{earlier:row(1),later:row(2),mean_delta_rating_points:0.06,top_box_delta_percentage_points:1.69,gaps:['two_recorded_snapshots_not_continuous_trend_or_stable_panel']}:null}}}
}
function display(results:OrchestrationResult[], components=results.map(r=>part([r.result_id])), sources:SourceRecord[]=[], gaps:string[]=[]) {
  return render(<OrchestrationResults results={results} components={components} sources={sources} gaps={gaps}/>)
}
function expand(title: string, index = 0) {
  const summary = screen.getAllByText(title, {selector: 'summary > span'})[index].parentElement!
  fireEvent.click(summary)
  return summary.parentElement!
}
describe('TASK-114 typed answer presentation',()=>{
 it.each(['success', 'unavailable'])('shows a %s lookup limitation beside cited passages with inspectable lookup details', outcome=>{
  const empty: OrchestrationResult = {result_id:'empty', tool:'text_sql', operation:'text_sql', selection:{status:'Suspended'},
   outcome, coverage:outcome === 'success' ? 'empty' : 'no_evidence', gaps:[], source_ids:[], payload:{kind:'records',records:[]}}
  const passage: SourceRecord = {...source, record_id:'performance_reviews:1:comments_comm:0:5', category:'performance_reviews',
   title:'Communication review', fields:{snippet:'Clear communication.'}}
  const written: OrchestrationResult = {...empty, result_id:'written', tool:'evidence_search', operation:'evidence_search', outcome:'success',
   coverage:'complete', source_ids:[passage.record_id], payload:{kind:'passages',records:[passage],categories:[]}}
  const text = outcome === 'success' ? 'The selected task lookup returned no matching records within its retrieval limits.' : 'The selected task lookup could not be completed.'
  display([empty, written], [{kind:'limitation',text,result_ids:['empty'],source_ids:[]}, part(['written'],'Communication is discussed.',[passage.record_id])], [passage], [text])
  const limitation = screen.getByRole('region',{name:'Data limitation'})
  expect(within(limitation).getByText(text)).toBeVisible()
  expect(screen.getAllByText(text)).toHaveLength(1)
  expect(within(limitation).queryByRole('button',{name:/Source/})).not.toBeInTheDocument()
  expect(screen.getByText('Communication is discussed.')).toBeVisible()
  expect(screen.getByText('“Clear communication.”')).not.toBeVisible()
  const details = expand('Selected task records')
  expect(details).toHaveAttribute('open')
  expect(within(details).getByText(outcome === 'success' ? /No matching evidence was returned/ : /Whether matching records exist is unknown/)).toBeVisible()
  expand('Written evidence')
  expect(screen.getByText('“Clear communication.”')).toBeVisible()
  fireEvent.click(screen.getAllByRole('button',{name:/Source 1:/})[0])
  expect(screen.getByRole('region',{name:'Selected source'})).toBeVisible()
 })
 it('uses readable narrative labels without changing original provenance',()=>{
  const record={...source,category:'performance_reviews',title:'performance_reviews / comments_comm',fields:{review_period:'2026-H1',snippet:'Exact passage'}}
  expect(sourceLabel(record)).toBe('Performance review (2026-H1)')
  expect(record.title).toBe('performance_reviews / comments_comm')
 })
 it('shows meaningful completion, relevant counts and plain limitations with metadata closed',()=>{
  const r=employee(); r.gaps=['some_future_gap']
  display([r])
  expand('Goal status completion')
  expect(screen.getByText('83.3%')).toBeVisible()
  expect(screen.getByText(/5 completed \/ 6 eligible/)).toBeVisible()
  expect(screen.getByText(/1 excluded status records; 1 unknown/)).toBeVisible()
  expect(screen.getByText(/additional data limitation/)).toBeVisible()
  expect(screen.getByText('some_future_gap',{exact:false,selector:'pre'})).not.toBeVisible()
  expect(screen.getByText('Definition and provenance · Goal status completion').closest('details')).not.toHaveAttribute('open')
 })
 it('distinguishes valid zero and a null percentage without sample citations',()=>{
  display([employee('zero',{...metric,completed:0,completion_pct:0}),employee('null',{...metric,completed:0,denominator:0,completion_pct:null})], [part(['zero','null'])])
  expand('All-time status completion')
  expect(screen.getByRole('table',{name:'All-time status completion'})).toBeVisible()
  expect(screen.getByText('0%')).toBeVisible()
  expect(screen.getByText('Not available')).toBeVisible()
  expect(screen.getByText('No eligible denominator is available.')).toBeVisible()
  expect(screen.queryByRole('button',{name:/Source/})).not.toBeInTheDocument()
 })
 it('renders task rows in returned order with real source actions and missing dates',()=>{
  const r:OrchestrationResult={...employee(),operation:'text_sql',payload:{kind:'records',records:[source,{...source,record_id:'project_tasks:8',title:'Second task',date:'2026-10-02'}]},source_ids:[source.record_id]}
  display([r],undefined,[source])
  expect(screen.getByText('1 source')).toBeVisible()
  expand('Selected task records')
  const rows=within(screen.getByRole('table',{name:'Returned task records'})).getAllByRole('row')
  expect(rows[1]).toHaveTextContent('Deliver proposalSuspendedDate not recorded')
  expect(rows[2]).toHaveTextContent('Second task')
  const sourceButton=within(screen.getByRole('table',{name:'Returned task records'})).getByRole('button',{name:/Source 1/})
  fireEvent.click(sourceButton)
  expect(screen.getByRole('region',{name:'Selected source'})).toHaveFocus()
  fireEvent.click(screen.getByText('Original source reference and recorded fields'))
  expect(screen.getByText('project_tasks:7',{selector:'code'})).toBeVisible()
  fireEvent.click(screen.getByText('Close source'))
  expect(sourceButton).toHaveFocus()
 })
 it('attributes original passage text and keeps locators distinct',()=>{
  const passage={...source,record_id:'performance_reviews:7:comments_comm:0:20',category:'performance_reviews',title:'Communication review',fields:{snippet:'<script>untrusted</script>',field_truncated:true,review_period:'2026-H1'}}
  const r:OrchestrationResult={...employee(),operation:'evidence_search',payload:{kind:'passages',records:[passage],categories:[]},source_ids:[passage.record_id],gaps:['Narrative search uses lexical OR tokens, limited sources.']}
  const {container}=display([r],undefined,[passage],r.gaps)
  expand('Written evidence')
  expect(screen.getByText('“<script>untrusted</script>”')).toBeVisible()
  expect(container.querySelector('script')).toBeNull()
  expect(screen.getByText(/limited keyword search/)).not.toBeVisible()
  fireEvent.click(screen.getByText('Definition and provenance · Written evidence'))
  expect(screen.getByText(/limited keyword search/)).toBeVisible()
  expect(screen.getByText(/prefix of the original field/)).toBeVisible()
  expect(screen.getByText('Performance review (2026-H1)')).toBeVisible()
 })
 it('uses review means, authorized population and signed server delta without ranking',()=>{
  const r:OrchestrationResult={...employee(),operation:'communication',payload:{kind:'review_comparison',unit:'rating_points',result:{...metadata,review:{subject_total:6,subject_valid:6,subject_null:0,subject_mean:3.87,eligible_peers:5,contributing_peers:4,peer_total:20,peer_valid:19,peer_null:1,peer_mean:3.58,peer_median:3.5,peer_min:2,peer_max:5,peer_population_stddev:1,delta_rating_points:0.29,gaps:['different_review_coverage_possible']}}}}
  display([r])
  expand('Communication ratings')
  expect(screen.getByText('+0.29 rating points')).toBeVisible()
  expect(screen.getByText(/4 contributing \/ 5 eligible authorized teammates/)).toBeVisible()
  expect(screen.getByText('Review coverage may differ between employees.')).toBeVisible()
 })
 it('keeps missing peer data and a failed independent retrieval distinct from zero',()=>{
  const r:OrchestrationResult={...employee(),operation:'communication',payload:{kind:'review_comparison',unit:'rating_points',result:{...metadata,review:{subject_total:1,subject_valid:1,subject_null:0,subject_mean:4,eligible_peers:0,contributing_peers:0,peer_total:0,peer_valid:0,peer_null:0,peer_mean:null,peer_median:null,peer_min:null,peer_max:null,peer_population_stddev:null,delta_rating_points:null,gaps:['no_authorized_peers','no_contributing_peers']}}}}
  const failed:OrchestrationResult={...employee('failed'),outcome:'unavailable',gaps:['database_unavailable'],payload:{kind:'employee_metric',unit:'percent',result:{...metadata,status:'unavailable',metric:null,sample_truncated:false}}}
  display([r,failed],[part(['one'])])
  expand('Communication ratings')
  expand('Goal status completion')
  expect(screen.getByText('No authorized teammates are available for comparison.')).toBeVisible()
  expect(screen.getByText('Change unavailable')).toBeVisible()
  expect(screen.getByText('The records service was unavailable.')).toBeVisible()
  expect(screen.getByText(/does not mean zero completion/)).toBeVisible()
 })
 it('renders Q12 endpoints, flags and server deltas with distinct units',()=>{
  display([survey()])
  expand('Survey comparison')
  expect(screen.getByText('+0.06 rating points')).toBeVisible()
  expect(screen.getByText('+1.69 percentage points')).toBeVisible()
  expect(screen.getByText('2021-01-01 – 2021-01-31')).toBeVisible()
  expect(screen.getAllByText('Stored suppression flag: Yes.')[0]).toBeVisible()
  expect(screen.getByText('Some item response counts are missing.')).toBeVisible()
  expect(screen.getByText('Any benchmark shown is synthetic.')).toBeVisible()
 })
 it('does not invent a delta for missing endpoints or missing comparisons',()=>{
  const r=survey(); if(r.payload.kind!=='q12_change') throw Error('fixture')
  r.payload.result.change!.mean_delta_rating_points=null
  r.payload.result.change!.gaps.push('missing_mean_score_endpoint')
  display([r])
  expand('Survey comparison')
  expect(screen.getByText('Change unavailable')).toBeVisible()
  expect(screen.getByText(/A mean score is missing/)).toBeVisible()
  expect(deltaText(null,'rating points')).toBe('Change unavailable')
 })
 it('keeps a failed comparison with usable recorded endpoints visible',()=>{
  const r=survey('q12_records');r.outcome='unavailable';r.gaps=['missing_comparison_record']
  display([r],[])
  expand('Survey comparison')
  expect(screen.getByText(/requested survey change is unavailable/)).toBeVisible()
  expect(screen.getByText('4.06')).toBeVisible()
  expect(screen.queryByText('+0.06 rating points')).not.toBeInTheDocument()
 })
 it('keeps discovery and unreferenced artifacts in supporting details',()=>{
  const discovery=survey('q12_records','discover'); const result=employee()
  display([discovery,result],[part(['survey','one'])])
  expand('Goal status completion')
  expect(screen.getByText('83.3%')).toBeVisible()
  expect(screen.getByText('Available selections only; no survey change was calculated by discovery.')).not.toBeVisible()
  expand('Available survey selections')
  expect(screen.getByRole('table',{name:'Available survey selections'})).toBeVisible()
  expect(screen.queryByText('4.06')).not.toBeInTheDocument()
 })
 it('resolves mixed/repeated links once, deduplicates notices and separates standing disclosures',()=>{
  const r=employee();r.gaps=['No eligible denominator']
  display([r],[part(['one','one']),part(['one'],'A related observation.')],[],['No eligible denominator','Unsupported relative review window.','References validate membership, not factual entailment.'])
  expect(screen.getAllByText('Goal status completion',{selector:'summary > span'})).toHaveLength(1)
  expect(screen.getAllByText('No eligible denominator')).toHaveLength(1)
  expect(screen.getByText('Unsupported relative review window.')).toBeVisible()
  expect(screen.getByText(/does not verify every statement/)).not.toBeVisible()
 })
 it('shows unsupported plain text and limitations without empty fabricated panels',()=>{
  render(<OrchestrationResults results={[]} answerText="I could not answer this question." gaps={['Continuous goal progress is unsupported.']}/>)
  expect(screen.getByText('I could not answer this question.')).toBeVisible()
  expect(screen.getByText('Continuous goal progress is unsupported.')).toBeVisible()
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
 })
})

it('shows optional Q12 guidance only in the sources and coverage disclosure', () => {
  const metadata = {status: 'partial' as const, knowledge_version: '1.0.0', schema_version: 'q12-knowledge.v1', entries: ['item.Q06'], limitations: [], omitted_detail: true}
  const {rerender} = render(<OrchestrationResults results={[]} interpretation={metadata} answerText="Recorded context and interpretation."/>)
  expect(screen.getByText('Recorded context and interpretation.')).toBeVisible()
  expect(screen.getByLabelText('Interpretation guidance')).not.toBeVisible()
  fireEvent.click(screen.getByText('About sources and coverage'))
  expect(screen.getByLabelText('Interpretation guidance')).toBeVisible()
  expect(screen.getByLabelText('Interpretation guidance')).toHaveTextContent('Q12 guidance 1.0.0 · partial')
  expect(screen.getByLabelText('Interpretation guidance')).toHaveTextContent('recorded evidence is cited separately')
  expect(screen.queryByRole('button', {name: /item.Q06/})).not.toBeInTheDocument()
  rerender(<OrchestrationResults results={[]} interpretation={{...metadata, status: 'unavailable'}}/>)
  expect(screen.getByLabelText('Interpretation guidance')).toHaveTextContent('unavailable')
  rerender(<OrchestrationResults results={[]} answerText="Older stored response"/>)
  expect(screen.queryByLabelText('Interpretation guidance')).not.toBeInTheDocument()
})

it('positions Q12 context above typed prose or the linked result in mixed findings', () => {
  const q12 = survey('q12_records', 'retrieve')
  const finding = part([q12.result_id], 'The employee records and group results are shown here.')
  const {rerender} = render(<OrchestrationResults results={[q12]} components={[finding]} q12Context/>)
  const groupResult = screen.getByText('Recorded group results', {selector: 'summary > span'}).closest('details')
  expect(screen.getByRole('heading', {name: 'Q12 context'}).nextElementSibling).toBe(groupResult)
  expect(groupResult).not.toHaveAttribute('open')
  expect(screen.queryByText('Returned survey selection')).not.toBeInTheDocument()
  rerender(<OrchestrationResults results={[q12]} components={[{...finding, kind: 'q12_records'}]} q12Context/>)
  expect(screen.getByRole('heading', {name: 'Q12 context'}).nextElementSibling).toHaveTextContent(finding.text)
  rerender(<OrchestrationResults results={[q12]} components={[finding]} q12Context={false}/>)
  expect(screen.queryByRole('heading', {name: 'Q12 context'})).not.toBeInTheDocument()
  expand('Recorded group results')
  expect(screen.getByRole('table', {name: 'Recorded group survey results'})).toHaveTextContent('Company: Company group')
})

it.each(['mixed', 'q12_records'] as const)('shows one Q12 context heading for %s findings and supporting discovery', kind => {
  const discovery = {...survey('q12_records', 'discover'), result_id: 'discovery'}
  const retrieval = survey('q12_records', 'retrieve')
  const comparison = {...survey(), result_id: 'comparison'}
  render(<OrchestrationResults results={[discovery, retrieval, comparison]} components={[
    {...part([retrieval.result_id], 'Recorded ratings provide group context.'), kind},
    {...part([comparison.result_id], 'Two waves show a change in the group rating.'), kind},
  ]} q12Context/>)

  const heading = screen.getByRole('heading', {name: 'Q12 context'})
  const expectedNext = kind === 'mixed'
    ? screen.getByText('Recorded group results', {selector: 'summary > span'}).closest('details')
    : screen.getByText('Recorded ratings provide group context.')
  expect(heading.nextElementSibling).toBe(expectedNext)
  expand('Recorded group results')
  expand('Survey comparison')
  expand('Available survey selections')
  expect(screen.getByRole('table', {name: 'Recorded group survey results'})).toBeVisible()
  expect(screen.getByRole('table', {name: 'Recorded survey comparison'})).toBeVisible()
  expect(screen.getByRole('table', {name: 'Available survey selections'})).toBeVisible()
})

it('labels discovery when it is the only Q12 result', () => {
  const discovery = survey('q12_records', 'discover')
  render(<OrchestrationResults results={[discovery]} q12Context/>)

  const selections = screen.getByText('Available survey selections', {selector: 'summary > span'}).closest('details')
  expect(screen.getByRole('heading', {name: 'Q12 context'}).nextElementSibling).toBe(selections)
})
