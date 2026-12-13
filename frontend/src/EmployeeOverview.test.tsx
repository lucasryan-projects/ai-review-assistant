import {act,fireEvent,render,screen,waitFor} from '@testing-library/react'
import {describe,it,expect,vi} from 'vitest'
import EmployeeOverview from './EmployeeOverview'
import type {OverviewData} from './EmployeeOverview'
const record={record_id:'performance_reviews:1',category:'reviews',title:'2026-Q3',status:null,date:null,fields:{rating_work_quality:4.2,rating_time_mgmt:3,rating_comm:null,rating_adapt:4,rating_overall:3.8}}
const data:OverviewData={as_of:'2026-11-17',year:2026,goals:{completed:0,total:1},training:{completed:0,total:0},delivery:{on_time:1,eligible:2,percent:50,missing_due:1,missing_completion:0,incomplete:1},reviews:[record],latest:{record,changes:{rating_overall:.3,rating_work_quality:.2,rating_time_mgmt:0,rating_comm:null,rating_adapt:-.1},previous_period:'2026-Q2'},goal_records:[{record_id:'employee_goals:2',category:'goals',title:'Recorded goal',status:'In Progress',date:null,fields:{end_date:'2026-12-31',complete_desc:'Recorded outcome'}}],latest_task:null,outstanding_training:[],overdue_tasks:[],gaps:[]}
const respond=(d:unknown)=>new Response(JSON.stringify(d),{status:200})
describe('Employee Overview',()=>{
 it('renders annual records, point changes, heatmap and canonical record links',async()=>{
  const open=vi.fn(),fetcher=vi.fn().mockImplementation(async () => respond(data));vi.stubGlobal('fetch',fetcher)
  render(<EmployeeOverview actorId={60} subjectId={62} onOpenGoals={vi.fn()} onOpenTasks={vi.fn()} onRecord={open}/>)
  expect(await screen.findByRole('heading',{name:'Review History'})).toBeVisible()
  expect(screen.getByText('+0.2 pts')).toBeVisible();expect(screen.getByText('-0.1 pts')).toBeVisible()
  expect(screen.getByLabelText('Work quality: increased by 0.2 rating points')).toHaveTextContent('+0.2 pts')
  expect(screen.getByLabelText('Adaptability: decreased by 0.1 rating points')).toHaveTextContent('-0.1 pts')
  expect(screen.getByLabelText('Time management: unchanged')).toHaveTextContent('0 pts')
  expect(screen.getByLabelText('Time management: unchanged')).not.toHaveTextContent(/[▲▼]/)
  expect(screen.getByLabelText('Communication: comparison unavailable')).not.toHaveTextContent(/[▲▼]/)
  const gain = screen.getByRole('meter',{name:'Work quality rating'}).querySelector<HTMLElement>('.rating-interval.positive')
  expect(gain).toHaveStyle({left:'75%', width:'5%'})
  const loss = screen.getByRole('meter',{name:'Adaptability rating'}).querySelector<HTMLElement>('.rating-interval.negative')
  expect(loss).toHaveStyle({left:'75%'})
  expect(parseFloat(loss!.style.width)).toBeCloseTo(2.5)
  expect(screen.getByRole('meter',{name:'Time management rating'}).querySelector('.rating-interval')).toBeNull()
  expect(screen.getByRole('meter',{name:'Work quality rating'})).toHaveAttribute('aria-valuemax','5')
  expect(screen.getByRole('meter',{name:'Overall score rating'})).toHaveAttribute('aria-valuenow','3.8')
  expect(screen.getAllByRole('meter').at(-1)).toHaveAccessibleName('Overall score rating')
  const lastCompetency = screen.getByRole('meter',{name:'Adaptability rating'}).closest('.rating-row')
  expect(Array.from(lastCompetency!.querySelectorAll('.rating-axis > span'), tick => tick.textContent))
    .toEqual(['1','2','3','4','5'])
  expect(screen.queryByText('Previous review')).not.toBeInTheDocument()
  expect(screen.getByTitle('Previous rating: 3.50')).toBeVisible()
  expect(screen.getByText('Recorded outcome')).toBeVisible()
  expect(screen.getByText('No overdue assignments.')).toBeVisible()
  fireEvent.click(screen.getByRole('button',{name:'Recorded goal'}));expect(open).toHaveBeenCalledWith('employee_goals:2')
  fireEvent.click(screen.getByRole('button',{name:'History Heatmap'}))
  expect(screen.getByRole('button',{name:'2026-Q3 Overall score: 3.8'})).toBeVisible()
  fireEvent.click(screen.getByRole('button',{name:'2026-Q3 Work quality: 4.2'}));expect(open).toHaveBeenCalledWith('performance_reviews:1')
  expect(screen.getByRole('button',{name:'2026-Q3 Communication: Not recorded'})).toHaveTextContent('—')
  expect(fetcher.mock.calls.filter(([url])=>String(url).endsWith("/overview"))).toHaveLength(1)
  fireEvent.click(screen.getByRole('button',{name:'Latest Profile'}));expect(screen.getByText('+0.2 pts')).toBeVisible()
  expect(screen.queryByRole('heading',{name:/Prepare the Review/})).toBeNull()
 })
 it('uses the shared enhanced color range and gradient while keeping raw scores and missing values',async()=>{
  const reviews=[
    {...record,fields:{rating_work_quality:3.8,rating_comm:null}},
    {...record,record_id:'performance_reviews:2',title:'2026-Q2',fields:{rating_work_quality:3.7}},
  ]
  vi.stubGlobal('fetch',vi.fn().mockImplementation(async () => respond({...data,reviews,latest:null,heatmap_scale:{minimum:3.25,maximum:4.25}})))
  const open=vi.fn()
  render(<EmployeeOverview actorId={60} subjectId={62} onOpenGoals={vi.fn()} onOpenTasks={vi.fn()} onRecord={open}/>)
  await screen.findByRole('heading',{name:'Review History'})
  fireEvent.click(screen.getByRole('button',{name:'History Heatmap'}))
  const higher=screen.getByRole('button',{name:'2026-Q3 Work quality: 3.8'})
  const lower=screen.getByRole('button',{name:'2026-Q2 Work quality: 3.7'})
  expect(screen.getAllByRole('columnheader').map(header=>header.textContent)).toEqual(['2026-Q2','2026-Q3'])
  expect(screen.getByRole('columnheader', {current: true})).toHaveTextContent('2026-Q3')
  expect(screen.getAllByRole('button',{name:/Work quality:/})).toEqual([lower,higher])
  expect(screen.getAllByRole('rowheader').map(header=>header.textContent)).toEqual(['Work quality','Time management','Communication','Adaptability','Overall score'])
  fireEvent.click(lower)
  expect(open).toHaveBeenCalledWith('performance_reviews:2')
  expect(higher).toHaveTextContent('3.8');expect(lower).toHaveTextContent('3.7')
  expect(higher.style.backgroundColor).not.toBe(lower.style.backgroundColor)
  // Close raw scores still receive a visible separation (at least 15 RGB levels).
  const channel=(button:HTMLElement)=>Number(button.style.backgroundColor.match(/\d+/)?.[0])
  expect(channel(lower)-channel(higher)).toBeGreaterThanOrEqual(15)
  expect(screen.getByRole('group',{name:'Review rating color scale'})).toHaveTextContent('Lower rating · 3.25')
  expect(screen.getByRole('group',{name:'Review rating color scale'})).toHaveTextContent('Higher rating · 4.25')
  expect(screen.getByText(/Colors follow this employee/)).toBeVisible()
  expect(screen.getByRole('button',{name:'2026-Q3 Communication: Not recorded'})).toHaveTextContent('—')
 })
 it('leaves all-missing history neutral without inventing a legend range',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockImplementation(async () => respond({...data,reviews:[{...record,fields:{}}],latest:null,heatmap_scale:null})))
  render(<EmployeeOverview actorId={60} subjectId={65} onOpenGoals={vi.fn()} onOpenTasks={vi.fn()} onRecord={vi.fn()}/>)
  await screen.findByRole('heading',{name:'Review History'})
  fireEvent.click(screen.getByRole('button',{name:'History Heatmap'}))
  expect(screen.getAllByRole('button',{name:/Not recorded/})).toHaveLength(5)
  expect(screen.queryByRole('group',{name:'Review rating color scale'})).not.toBeInTheDocument()
 })
 it('retries failure and ignores stale subject data',async()=>{
  let finish!:(r:Response)=>void
  let attempts = 0
  const fetcher = vi.fn(async (url:string) => {
    if (!url.endsWith('/overview')) return respond(null)
    if (url.includes('/62/')) return new Promise<Response>(resolve => { finish = resolve })
    if (++attempts === 1) return Response.json({detail:{message:'Unavailable'}},{status:503})
    return respond({...data,latest:null,reviews:[],goal_records:[],goals:{completed:0,total:0},delivery:{...data.delivery,eligible:0,percent:null}})
  })
  vi.stubGlobal('fetch',fetcher)
  const view=render(<EmployeeOverview key={62} actorId={60} subjectId={62} onOpenGoals={vi.fn()} onOpenTasks={vi.fn()} onRecord={vi.fn()}/>)
  view.rerender(<EmployeeOverview key={65} actorId={60} subjectId={65} onOpenGoals={vi.fn()} onOpenTasks={vi.fn()} onRecord={vi.fn()}/>)
  expect(await screen.findByRole('alert')).toHaveTextContent('Unavailable')
  finish(respond(data));fireEvent.click(screen.getByRole('button',{name:'Retry dashboard'}))
  expect(await screen.findByText('No goals recorded for 2026.')).toBeVisible()
  await waitFor(()=>expect(screen.queryByText('Recorded goal')).not.toBeInTheDocument())
  expect(screen.queryByRole('meter')).not.toBeInTheDocument()
 })
})

it('places a scoped insight before Recent Activity and withholds it on report switch',async()=>{
  const artifact={employee_id:62,manager_id:60,method:'model',narrative:'A scoped team finding.',evidence:{
    source:'Fixture team · Team Q12',period:'Fixture wave',display:{value:2.343,label:'Q04 team mean'}}}
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>respond(url.endsWith('/team-q12')?artifact:data)))
  const props={actorId:60,onOpenGoals:vi.fn(),onOpenTasks:vi.fn(),onRecord:vi.fn()}
  const view=render(<EmployeeOverview {...props} subjectId={62}/>)
  const banner=await screen.findByRole('complementary',{name:'Team engagement insight'})
  expect(banner).toHaveTextContent('2.34')
  expect(banner).toHaveTextContent('Team Q12 · Fixture wave')
  expect(banner).not.toHaveTextContent('Fixture team')
  expect(screen.getByRole('img',{name:'AI-generated insight'})).toBeVisible()
  expect(banner.nextElementSibling).toHaveTextContent('Recent Activity')
  view.rerender(<EmployeeOverview {...props} subjectId={65}/>)
  expect(screen.queryByText(artifact.narrative)).toBeNull()
  await screen.findByRole('heading',{name:'Review History'})
  expect(screen.queryByText(artifact.narrative)).toBeNull()
})

it('clears the agenda on subject change and withholds goal access when the new read fails', async () => {
  const agenda = {manager_id:60, employee_id:62, can_view_goals:true, narratives:{
    'agenda-headline':{narrative:'This conversation: discuss the handoff.', source:'Task', period:'2026-09-24'},
    'agenda-support':{narrative:'Requested a weekly review.', source:'Self-assessment', period:'2026-Q3'},
  }}
  vi.stubGlobal('fetch', vi.fn(async (url:string) => {
    if (url.endsWith('/agenda')) return url.includes('/62/') ? respond(agenda) : new Response('{}', {status:403})
    return respond(url.endsWith('/team-q12') ? null : data)
  }))
  const props = {actorId:60,onOpenGoals:vi.fn(),onOpenTasks:vi.fn(),onRecord:vi.fn()}
  const view = render(<EmployeeOverview {...props} subjectId={62}/>)
  await screen.findByRole('button', {name:'See her goals'})
  expect(screen.getByText('Requested a weekly review.')).toBeVisible()
  expect(screen.getAllByText('Insight unavailable.')).toHaveLength(2)
  expect(screen.getByRole('button',{name:'See her goals'})).toBeVisible()
  expect(screen.getByText('No goal is set for Q4 2026 yet.')).toBeVisible()
  view.rerender(<EmployeeOverview {...props} subjectId={65}/>)
  expect(screen.queryByText('Requested a weekly review.')).toBeNull()
  await screen.findByRole('heading', {name:'Requested support'})
  expect(screen.getByText('Conversation agenda unavailable.')).toBeVisible()
  expect(screen.queryByRole('button',{name:'See goals'})).toBeNull()
})

it('shows one loading status until all sections settle on opening and reopening', async () => {
  let finishInsight!: (response: Response) => void
  let finishAgenda!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.endsWith('/team-q12')) return new Promise<Response>(resolve => { finishInsight = resolve })
    if (url.endsWith('/agenda')) return new Promise<Response>(resolve => { finishAgenda = resolve })
    return respond(data)
  }))
  const props = {actorId:60, subjectId:62, onOpenGoals:vi.fn(), onOpenTasks:vi.fn(), onRecord:vi.fn()}
  const view = render(<EmployeeOverview {...props}/>)
  function expectLoading() {
    expect(screen.getByRole('status')).toHaveTextContent('Loading employee overview…')
    expect(screen.queryByRole('heading', {name:'Before you walk in'})).toBeNull()
    expect(screen.queryByRole('heading', {name:'Review History'})).toBeNull()
    expect(screen.queryByRole('heading', {name:/Prepare the Review/})).toBeNull()
  }
  await act(async () => finishAgenda(respond(null)))
  expectLoading()
  await act(async () => finishInsight(respond(null)))
  expect(screen.getByRole('heading', {name:'Review History'})).toBeVisible()
  expect(screen.getByRole('heading', {name:'Before you walk in'})).toBeVisible()
  view.rerender(<EmployeeOverview {...props} active={false}/>)
  view.rerender(<EmployeeOverview {...props} active/>)
  expectLoading()
  await act(async () => finishAgenda(new Response('{}', {status:503})))
  expect(screen.getByText('Conversation agenda unavailable.')).toBeVisible()
  expect(screen.getByRole('heading', {name:'Review History'})).toBeVisible()
  expect(screen.getByRole('heading', {name:'Recent Activity'})).toBeVisible()
  expect(screen.queryByRole('status')).toBeNull()
})
