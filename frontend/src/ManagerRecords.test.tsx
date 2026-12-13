import {StrictMode} from 'react'
import {fireEvent,render,screen,waitFor,within} from '@testing-library/react'
import {describe,it,expect,vi} from 'vitest'
import {Conversation,WorkRecords} from './ManagerRecords'
import TeamOverview from './TeamOverview'
import {STARTER} from './api/demo'

const record={record_id:'employee_goals:1',category:'goals',title:'Recorded goal',status:null,date:null,fields:{complete_desc:null}}
function respond(body:unknown){return new Response(JSON.stringify(body),{status:200})}
describe('imported manager features',()=>{
 it('loads scoped records, retries failures and preserves missing values',async()=>{
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({detail:{message:'Unavailable'}}),{status:503})).mockImplementation(()=>Promise.resolve(respond({employee:{employee_id:7,display_name:'Report 7',position_title:'Analyst',department_name:null,employment_status:'Active'},records:[record],counts:{goals:1},gaps:[]})))
  vi.stubGlobal('fetch',fetcher)
  render(<WorkRecords actorId={60} subjectId={7}/>)
  expect(await screen.findByRole('alert')).toHaveTextContent('Unavailable')
  fireEvent.click(screen.getByText('Retry records'))
  fireEvent.click(await screen.findByText('Recorded goal'))
  expect((await screen.findAllByText('Not recorded'))[0]).toBeVisible()
  expect(fetcher.mock.calls[1][0]).toMatch('/manager/reports/7/record')
  expect(fetcher.mock.calls[1][1].headers['X-Demo-Employee-Id']).toBe('60')
 })
 it('shows answer sources and clears history',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(respond({mode:'openai',content:{answer:'Recorded context',discussion_questions:['Discuss support'],data_gaps:[],cited_record_ids:[record.record_id]},sources:[record]})))
  render(<StrictMode><Conversation actorId={60} subjectId={7}/></StrictMode>)
  fireEvent.click(screen.getByRole('button',{name:`${STARTER} ↗`}))
  expect(screen.getByLabelText('Your question or draft thoughts')).toHaveValue(STARTER)
  expect(fetch).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('Prepare with AI'))
  await screen.findByText('Discuss support')
  fireEvent.click(screen.getByText('About sources and coverage'))
  expect(screen.getByText('Recorded goal')).toBeVisible()
  expect(screen.queryByRole('heading',{name:'Draft report'})).toBeNull()
  fireEvent.click(screen.getByText('Session answers (1)'))
  fireEvent.click(screen.getByText('Clear conversation'))
  expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
 })
 it('ignores late conversation responses after subject switch',async()=>{
  let finish!:(r:Response)=>void
  vi.stubGlobal('fetch',vi.fn(()=>new Promise<Response>(r=>{finish=r})))
  const view=render(<Conversation key={7} actorId={60} subjectId={7}/>)
  fireEvent.click(screen.getByText('Prepare with AI'))
  view.rerender(<Conversation key={8} actorId={60} subjectId={8}/>)
  finish(respond({mode:'openai',content:{answer:'Late context',discussion_questions:[],data_gaps:[],cited_record_ids:[]},sources:[]}))
  await waitFor(()=>expect(screen.queryByText('Late context')).not.toBeInTheDocument())
  expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
 })
 it('shows stored Q12 suppression metadata without hiding small groups',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(respond({groups:[{group_id:1,group_name:'Team A',group_type:'Team'}],surveys:[{survey_id:1,reporting_period:'Wave A'}],scope_note:'Group context',truncated:false,results:[{group_id:1,survey_id:1,category_aggregates:[{category_id:'basic_needs',label:'Basic Needs',question_ids:['Q01','Q02'],mean_score:4,included_mean_count:1}],strongest:['Q01'],opportunities:['Q01'],fours:['Q01'],items:[{question_id:'Q01',text:'Recorded statement',engagement_need:null,mean_score:4.123456,top_box_pct:53.76344086,benchmark_pct:null,response_count:1,score_1_count:null,score_2_count:0,score_3_count:0,score_4_count:1,score_5_count:0,is_suppressed:true}]}]})))
  render(<TeamOverview actorId={60}/>)
  fireEvent.click(await screen.findByText('Survey results'))
  expect(within(screen.getByRole('region',{name:'Q12 survey results'})).getByText('Recorded statement')).toBeVisible()
  expect(screen.getByText('Yes')).toBeVisible()
  const results = within(screen.getByRole('region',{name:'Q12 survey results'}))
  expect(results.getByText('4.12')).toBeVisible()
  expect(results.getByText('53.76')).toBeVisible()
  expect(screen.getByRole('region',{name:'Q12 survey results'})).toHaveAttribute('tabindex','0')
  fireEvent.click(screen.getByRole('button',{name:/Basic Needs category mean/}))
  expect(screen.getByRole('meter',{name:'Q01 mean rating'})).toHaveAttribute('value','4.123456')
 })
})

const alphaSources=[
 {record_id:'project_tasks:14',category:'project_tasks',title:'Task label',status:'Suspended',date:null,fields:{status:'Suspended',completion_date:null}},
 {record_id:'performance_reviews:1:comments_comm:0:5',category:'performance_reviews',title:'Review passage',status:null,date:null,fields:{row_id:'performance_reviews:1',field:'comments_comm',start:0,end:5,snippet:'First',review_period:null}},
 {record_id:'performance_reviews:1:comments_comm:500:506',category:'performance_reviews',title:'Review passage two',status:null,date:null,fields:{row_id:'performance_reviews:1',field:'comments_comm',start:500,end:506,snippet:'Second',review_period:null}},
]
const alphaAnswer={mode:'alpha',content:{answer:'Tasks and narratives',discussion_questions:['What support would help?'],data_gaps:['Bounded lexical search'],cited_record_ids:alphaSources.map(s=>s.record_id)},sources:alphaSources,
 sections:[{text:'Recorded task is Suspended.',citations:['project_tasks:14']},{text:'Recorded narrative passages.',citations:alphaSources.slice(1).map(s=>s.record_id)}],
 execution:[{tool:'text_sql',outcome:'success',evidence_count:1,duration_ms:10,coverage:'complete'},{tool:'evidence_search',outcome:'success',evidence_count:2,duration_ms:15,coverage:'partial'}],model_calls:3,controller_turns:2}

describe('TASK-110 rendered conversation alpha',()=>{
 it.each([
  {partial: true, trace: true}, {partial: true, trace: false}, {partial: false, trace: true},
 ])('keeps coverage at the response footer without discussion questions (%j)', async ({partial, trace}) => {
  const reply = {...alphaAnswer, partial, execution: trace ? alphaAnswer.execution : undefined,
    content: {...alphaAnswer.content, discussion_questions: []}}
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respond(reply)))
  render(<Conversation actorId={60} subjectId={7} alpha/>)
  fireEvent.click(screen.getByText('Prepare with AI'))
  const coverage = await screen.findByText('About sources and coverage')
  expect(screen.queryByRole('heading', {name: 'Questions to explore'})).not.toBeInTheDocument()
  const warning = screen.queryByText(/Some requested information is incomplete/)
  expect(Boolean(warning)).toBe(partial)
  const execution = screen.queryByText(/Execution details/)
  expect(Boolean(execution)).toBe(trace)
  if (warning) expect(coverage.compareDocumentPosition(warning) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  if (execution) expect((warning ?? coverage).compareDocumentPosition(execution) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  fireEvent.click(coverage)
  const source = within(coverage.closest('details')!).getByRole('button', {name: /Source 2:/})
  fireEvent.click(source)
  expect(screen.getByRole('region', {name: 'Selected source'})).toHaveFocus()
  fireEvent.click(screen.getByRole('button', {name: 'Close source'}))
  expect(source).toHaveFocus()
 })
 it('shows supported starters, cited sections, distinct passage locators and actual trace',async()=>{
  const fetcher=vi.fn().mockResolvedValue(respond(alphaAnswer));vi.stubGlobal('fetch',fetcher)
  render(<Conversation actorId={60} subjectId={7} alpha/>)
  const coverage=screen.getByText(/Answers use limited samples/)
  expect(coverage).toBeVisible()
  expect(screen.getByRole('button',{name:'Hide details'})).toHaveAttribute('aria-expanded','true')
  fireEvent.click(screen.getByRole('button',{name:'Hide details'}))
  expect(coverage).not.toBeVisible()
  expect(screen.getByRole('button',{name:'Show details'})).toHaveAttribute('aria-expanded','false')
  fireEvent.click(screen.getByRole('button',{name:'Show details'}))
  expect(coverage).toBeVisible()
  expect(screen.queryByRole('button',{name:`${STARTER} ↗`})).not.toBeInTheDocument()
  expect(screen.getByLabelText('Your question or draft thoughts')).toHaveAttribute('maxlength','1000')
  fireEvent.click(screen.getByText('Prepare with AI'))
  expect(await screen.findByText('Recorded task is Suspended.')).toBeVisible()
  expect(screen.getByText(/Execution details · 2 tool dispatches · 3 model calls/)).toBeVisible()
  expect(screen.getByText('text_sql: success · 1 sources · complete · 10 ms')).not.toBeVisible()
  fireEvent.click(screen.getByText(/Execution details · 2/))
  expect(screen.getByText('text_sql: success · 1 sources · complete · 10 ms')).toBeVisible()
  fireEvent.click(screen.getAllByRole('button',{name:/Source 2: Performance review \(date not recorded\)/})[0])
  expect(screen.getByText('“First”')).toBeVisible()
  fireEvent.click(screen.getByRole('button',{name:'Close source'}))
  fireEvent.click(screen.getAllByRole('button',{name:/Source 3: Performance review \(date not recorded\)/})[0])
  expect(screen.getByText('“Second”')).toBeVisible()
  fireEvent.click(screen.getByText('Original source reference and recorded fields'))
  expect(screen.getByText('performance_reviews:1:comments_comm:500:506',{selector:'code'})).toBeVisible()
  expect(fetcher.mock.calls[0][0]).toMatch('/manager/reports/7/conversation')
 })
 it.each([
  {status: 503, body: JSON.stringify({detail: {message: 'Alpha unavailable'}}), message: 'Alpha unavailable'},
  {status: 500, body: 'Internal Server Error', message: 'The request could not be completed.'},
 ])('retries an HTTP $status without treating it as a connection failure',async({status, body, message})=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValueOnce(new Response(body,{status})).mockResolvedValueOnce(respond(alphaAnswer)))
  render(<Conversation actorId={60} subjectId={7} alpha/>)
  fireEvent.click(screen.getByText('Prepare with AI'))
  expect(await screen.findByRole('alert')).toHaveTextContent(message)
  expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('Prepare with AI'))
  expect(await screen.findByText('Recorded task is Suspended.')).toBeVisible()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
 })
 it.each(['subject','actor'])('clears trace and ignores late output after %s changes without relying on remount',async(kind)=>{
  let finish!:(r:Response)=>void
  const fetcher=vi.fn().mockResolvedValueOnce(respond(alphaAnswer)).mockImplementationOnce(()=>new Promise<Response>(r=>{finish=r}))
  vi.stubGlobal('fetch',fetcher)
  const view=render(<Conversation actorId={60} subjectId={7} alpha/>)
  fireEvent.click(screen.getByText('Prepare with AI'))
  await screen.findByText('Recorded task is Suspended.')
  fireEvent.click(screen.getByText('Prepare with AI'))
  view.rerender(<Conversation actorId={kind==='actor'?69:60} subjectId={kind==='subject'?8:7} alpha/>)
  expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true)
  finish(respond(alphaAnswer))
  await waitFor(()=>expect(screen.queryByText('Recorded task is Suspended.')).not.toBeInTheDocument())
  expect(screen.queryByText(/Execution details ·/)).not.toBeInTheDocument()
  expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
 })
})

describe('TASK-113 typed analytics handoff',()=>{
 it('renders server metric fields, nulls, definition and result references without row citations',async()=>{
  const result={...alphaAnswer,sources:[],sections:[{text:'Goal status completion context.',citations:[],result_ids:['result:request:1']}],
   results:[{result_id:'result:request:1',tool:'employee_analytics',operation:'goal_status_completion',selection:{operation:'goal_status_completion',window:'all_time'},outcome:'success',coverage:'complete_population',gaps:['No eligible denominator'],source_ids:[],payload:{kind:'employee_metric',unit:'percent',result:{status:'success',definition_id:'goal_status_completion:v1',source_mapping:[['table','employee_goals']],metric:{total:0,completed:0,denominator:0,completion_pct:null},sources:[],sample_truncated:false}}}]}
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(respond(result)))
  const view=render(<Conversation actorId={60} subjectId={62} alpha/>)
  fireEvent.click(screen.getByText('Prepare with AI'))
  expect(await screen.findByText('Goal status completion context.')).toBeVisible()
  expect(screen.getByLabelText('Answer findings and coverage')).toHaveTextContent('Not available')
  expect(screen.getByLabelText('Answer findings and coverage')).toHaveTextContent('0 completed / 0 eligible')
  expect(screen.queryByText('Full authorized population')).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('Goal status completion',{selector:'summary > span'}))
  fireEvent.click(screen.getByText('Definition and provenance · Goal status completion'))
  expect(screen.getByText('goal_status_completion:v1',{selector:'p'})).toBeVisible()
  view.rerender(<Conversation actorId={60} subjectId={63} alpha/>)
  expect(screen.queryByLabelText('Answer findings and coverage')).not.toBeInTheDocument()
 })
})

describe('Q12 context switch',()=>{
 it('retains each question’s Q12 heading from its own setting', async () => {
  const component = {kind: 'q12_records', text: 'The company group recorded the Q12 results.', result_ids: [], source_ids: []}
  const withQ12 = {...alphaAnswer, components: [component]}
  const fetcher = vi.fn().mockImplementationOnce(() => Promise.resolve(respond(withQ12)))
    .mockImplementationOnce(() => Promise.resolve(respond(withQ12))).mockImplementationOnce(() => Promise.resolve(respond(alphaAnswer)))
  vi.stubGlobal('fetch', fetcher)
  render(<Conversation actorId={60} subjectId={62} alpha/>)
  const submit = screen.getByText('Prepare with AI')
  const toggle = screen.getByRole('switch', {name: 'Use Q12 context'})
  fireEvent.click(submit)
  expect(await screen.findByRole('heading', {name: 'Q12 context'})).toBeVisible()
  fireEvent.click(toggle)
  expect(screen.getByRole('heading', {name: 'Q12 context'})).toBeVisible()
  fireEvent.click(submit)
  await screen.findByText('Session answers (2)')
  const current = document.querySelector('.conversation-body > article') as HTMLElement
  expect(within(current).getByText(component.text)).toBeVisible()
  expect(within(current).queryByRole('heading', {name: 'Q12 context'})).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('Session answers (2)'))
  expect(screen.getByRole('heading', {name: 'Q12 context'})).toBeVisible()
  fireEvent.click(toggle)
  fireEvent.click(submit)
  await screen.findByText('Session answers (3)')
  expect(within(document.querySelector('.conversation-body > article') as HTMLElement)
    .queryByRole('heading', {name: 'Q12 context'})).not.toBeInTheDocument()
 })
 it('sends the selected mode for each request in the compact preparation tool',async()=>{
  const fetcher=vi.fn().mockImplementation(()=>Promise.resolve(respond(alphaAnswer)))
  vi.stubGlobal('fetch',fetcher)
  render(<Conversation actorId={60} subjectId={62} alpha compact/>)
  fireEvent.click(screen.getByRole('button',{name:'Locate support needs'}))
  const toggle=screen.getByRole('switch',{name:'Use Q12 context'})
  expect(toggle).toBeChecked()
  fireEvent.click(screen.getByRole('button',{name:'Send question'}))
  await screen.findByText('Session answers (1)')
  expect(JSON.parse(fetcher.mock.calls[0][1].body).q12_context).toBe(true)
  fireEvent.click(toggle)
  expect(toggle).not.toBeChecked()
  expect(toggle).toHaveAccessibleDescription(/Q12 interpretation guidance is off/)
  fireEvent.click(screen.getByRole('button',{name:'Locate support needs'}))
  fireEvent.click(screen.getByRole('button',{name:'Send question'}))
  await screen.findByText('Session answers (2)')
  expect(JSON.parse(fetcher.mock.calls[1][1].body).q12_context).toBe(false)
  expect(toggle).not.toBeChecked()
  fireEvent.click(toggle)
  fireEvent.click(screen.getByRole('button',{name:'Locate support needs'}))
  fireEvent.click(screen.getByRole('button',{name:'Send question'}))
  await screen.findByText('Session answers (3)')
  expect(JSON.parse(fetcher.mock.calls[2][1].body).q12_context).toBe(true)
 })
 it.each(['subject','actor'])('freezes the submitted switch while busy and resets on %s change',async(kind)=>{
  let finish!:(r:Response)=>void
  const fetcher=vi.fn().mockImplementation(()=>new Promise<Response>(r=>{finish=r}))
  vi.stubGlobal('fetch',fetcher)
  const view=render(<Conversation actorId={60} subjectId={62} alpha/>)
  fireEvent.click(screen.getByRole('switch',{name:'Use Q12 context'}))
  fireEvent.click(screen.getByText('Prepare with AI'))
  expect(screen.getByRole('switch',{name:'Use Q12 context'})).toBeDisabled()
  expect(JSON.parse(fetcher.mock.calls[0][1].body).q12_context).toBe(false)
  view.rerender(<Conversation actorId={kind==='actor'?69:60} subjectId={kind==='subject'?63:62} alpha/>)
  expect(screen.getByRole('switch',{name:'Use Q12 context'})).toBeChecked()
  expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true)
  finish(respond(alphaAnswer))
  await waitFor(()=>expect(screen.queryByText('Recorded task is Suspended.')).not.toBeInTheDocument())
 })
 it('does not offer an unsupported setting in the legacy conversation',()=>{
  render(<Conversation actorId={60} subjectId={62}/>)
  expect(screen.queryByRole('switch',{name:'Use Q12 context'})).not.toBeInTheDocument()
 })
})
