import type { BriefEntry, ReviewBrief } from './reviewBrief'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'

beforeEach(() => vi.stubEnv('VITE_ENABLE_DEMO_LOGIN', 'false'))
afterEach(() => vi.unstubAllEnvs())

const employee = (id = 7) => ({ employee_id: id, display_name: `Report ${id}`, position_title: 'Analyst', department_name: null, employment_status: 'Active' })
const SUPPORT_SHORTCUT = 'What development or support needs has this employee raised in their reviews or self-assessments?'
const preparedQuestions = [
  'What should I acknowledge about the work on “Operations handoff”?',
  'What next step could I discuss for “Branch checklist”?',
]
const starterPath = (employeeId: number) => `/api/manager/reports/${employeeId}/insights/conversation-starters`
const metric = { total: 2, completed: 1, denominator: 2, completion_pct: 50, statuses: { Complete: 1, 'In Progress': 1 }, definition: 'Record count definition' }
const source = { record_id: 'project_tasks:4', record_type: 'project_tasks', label: 'Recorded task', status: 'Complete', date: null, date_label: 'Completion date' }
const dashboard = (id = 7) => ({ employee: employee(id), team_name: null, hire_date: '2020-01-01', role_start_date: '2021-01-01', as_of: '2026-10-28', tasks: metric, training: metric, sources: [source], data_gaps: ['No review-period comparison.'] })
function setup(assistantMode: 'simulated' | 'openai' = 'openai', engagement: unknown = {groups:[],surveys:[],results:[],scope_note:'Group context',truncated:false}, beta = false) {
  localStorage.clear()
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    let body: unknown
    if (url.endsWith('/health')) body = { status: 'ok' }
    else if (url.endsWith('/demo/personas')) body = { demo: true, assistant_mode: assistantMode, orchestration_alpha: beta, personas: [{ employee_id: 60, display_name: 'Manager persona', role: 'manager' }, { employee_id: 69, display_name: 'Employee persona', role: 'employee' }, { employee_id: 1, display_name: 'HR persona', role: 'hr_admin' }] }
    else if (url.endsWith('/demo/me')) {
      const id = (options.headers as Record<string, string>)['X-Demo-Employee-Id']
      body = { persona: { employee_id: Number(id), display_name: id === '60' ? 'Manager persona' : id === '69' ? 'Employee persona' : 'HR persona', role: id === '60' ? 'manager' : id === '69' ? 'employee' : 'hr_admin' }, employee: { ...employee(Number(id)), team_name: 'Branch Operations', department_name: 'Retail Banking' } }
    } else if (url.endsWith('/manager/reports')) body = { reports: [employee(7), employee(8)], next_after_employee_id: null }
    else if (url.endsWith('/dashboard')) body = dashboard(url.includes('/8/') ? 8 : 7)
    else if (url.endsWith('/overview')) body = {as_of:'2026-11-17',year:2026,goals:{completed:0,total:1},training:{completed:0,total:0},delivery:{on_time:0,eligible:0,percent:null,missing_due:0,missing_completion:0,incomplete:0},reviews:[],latest:null,goal_records:[],latest_task:null,outstanding_training:[],overdue_tasks:[],gaps:[]}
    else if (url.endsWith('/insights/agenda')) body = {manager_id:60,employee_id:7,can_view_goals:true,narratives:{}}
    else if (url.endsWith('/insights/conversation-starters')) body = {questions:[null, null]}
    else if (url.endsWith('/record')) body = {employee:employee(7),records:[{record_id:'employee_goals:1',category:'goals',title:'Recorded goal',status:'In Progress',date:null,fields:{goal_description:'Source goal'}}],counts:{goals:1},gaps:[]}
    else if (url.endsWith('/engagement')) body = engagement
    else if (url.endsWith('/review-sessions')) body = {manager_id:60, employee_id:url.includes('/8/') ? 8 : 7,
      period:{year:2026}, state:'draft', review_session_id:'session', brief_id:'brief', evidence:[]}
    else if (url.endsWith('/conversation')) body = {mode:'openai',content:{answer:'Preparation for this report.',discussion_questions:[],data_gaps:[],cited_record_ids:[]},sources:[]}
    else throw new Error('Unexpected request')
    return new Response(JSON.stringify(body), { status: 200 })
  }))
  render(<App />)
}

describe('manager demo workflow', () => {
  it('lands on Employees and auto-opens the assistant after each selected overview loads', async () => {
    vi.stubEnv('VITE_ENABLE_DEMO_LOGIN', 'true')
    setup()
    const request = vi.mocked(fetch)
    const original = request.getMockImplementation()!
    const jessica = {...employee(62), display_name: 'Jessica Garza'}
    let finishOverview!: () => void
    const overviewGate = new Promise<void>(resolve => { finishOverview = resolve })
    request.mockImplementation((url, options) => {
      if (url === '/api/manager/reports') return Promise.resolve(Response.json({reports: [jessica, employee(8)], next_after_employee_id: null}))
      if (url === '/api/manager/reports/62/dashboard') return Promise.resolve(Response.json({...dashboard(62), employee: jessica}))
      if (url === '/api/manager/reports/62/overview') return overviewGate.then(() => original(url, options))
      return original(url, options)
    })
    vi.useFakeTimers()
    fireEvent.click(screen.getByRole('button', {name: 'Sign in'}))
    await act(() => vi.advanceTimersByTimeAsync(30000))
    expect(screen.getByRole('heading', {name: 'Prepare with context.'})).toBeVisible()
    expect(request.mock.calls.some(([url]) => String(url).endsWith('/dashboard'))).toBe(false)
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.click(screen.getByRole('button', {name: /Jessica Garza/}))
    await act(() => vi.advanceTimersByTimeAsync(10000))
    expect(screen.getByText('Loading employee overview…')).toBeVisible()
    expect(screen.queryByRole('dialog')).toBeNull()
    await act(async () => finishOverview())
    await act(() => vi.advanceTimersByTimeAsync(999))
    expect(screen.getByRole('button', {name: 'Ask about Jessica'})).toBeVisible()
    await act(() => vi.advanceTimersByTimeAsync(1))
    expect(screen.getByRole('dialog', {name: 'Review assistant for Jessica Garza'})).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: 'Close chat'}))
    expect(screen.getByRole('button', {name: 'Ask about Jessica'})).toHaveFocus()
    await act(() => vi.advanceTimersByTimeAsync(2000))
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.click(screen.getByRole('button', {name: 'Show direct reports'}))
    fireEvent.click(screen.getByRole('button', {name: /Report 8/}))
    await act(() => vi.advanceTimersByTimeAsync(0))
    await act(() => vi.advanceTimersByTimeAsync(2500))
    expect(screen.getByRole('dialog', {name: 'Review assistant for Report 8'})).toBeVisible()
  })
  it.each(['60', '69', '1'])('opens AI Governance for persona %s and returns to the overview', async id => {
    setup()
    await screen.findByRole('option', {name: /Manager persona/})
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target: {value: id}})
    const governance = await screen.findByRole('button', {name: 'AI Governance'})
    const requests = vi.mocked(fetch)
    const initialRequestCount = requests.mock.calls.length
    fireEvent.click(governance)
    expect(governance).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('heading', {name: 'AI Governance Center'})).toBeVisible()
    expect(screen.getByRole('heading', {name: 'Benchmark Performance'})).toBeVisible()
    expect(screen.getByText('Evaluated answers')).toBeVisible()
    const methodology = screen.getByText('About This Evaluation').closest('summary')!
    expect(methodology.parentElement).not.toHaveAttribute('open')
    fireEvent.click(methodology)
    expect(screen.getByText('53.1%')).toBeVisible()
    fireEvent.click(screen.getByText('Evidence grounding'))
    expect(screen.getByRole('table', { name: 'Evidence grounding' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: 'Appeals & Feedback'}))
    fireEvent.click(screen.getByRole('button', {name: 'Open submit an appeal'}))
    expect(screen.getByRole('button', {name: 'Submit unavailable'})).toBeDisabled()
    fireEvent.click(screen.getByRole('button', {name: 'Model Performance'}))
    expect(screen.getByRole('heading', {name: 'Benchmark Performance'})).toBeVisible()
    expect(screen.getByText('About This Evaluation').closest('details')).not.toHaveAttribute('open')
    expect(requests).toHaveBeenCalledTimes(initialRequestCount)
    fireEvent.click(screen.getByRole('button', {name: id === '69' ? 'Your Overview' : 'Employees'}))
    expect(screen.queryByRole('heading', {name: 'AI Governance Center'})).not.toBeInTheDocument()
  })
  it('opens Appeals & Feedback from the assistant without sending the draft', async () => {
    setup()
    await openForReview()
    await screen.findByRole('button', {name: 'Open review brief'})
    const drawer = within(screen.getByRole('dialog', {name: 'Review assistant for Report 7'}))
    const draft = drawer.getByRole('textbox', {name: 'Your question or draft thoughts'})
    fireEvent.change(draft, {target: {value: 'Draft question'}})
    const send = drawer.getByRole('button', {name: 'Send question'})
    const reportIssue = drawer.getByRole('button', {name: 'Report an issue'})
    expect(send).toBeEnabled()
    expect(reportIssue.nextElementSibling).toBe(send)

    fireEvent.click(reportIssue)

    const governance = screen.getByRole('button', {name: 'AI Governance'})
    expect(governance).toHaveAttribute('aria-current', 'page')
    expect(governance).toHaveFocus()
    expect(screen.getByRole('button', {name: 'Appeals & Feedback'})).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('heading', {name: 'Report an Issue'})).toBeVisible()
    expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).endsWith('/conversation'))).toBe(false)

    fireEvent.click(screen.getByRole('button', {name: 'Employees'}))
    expect(draft).toBeVisible()
    expect(draft).toHaveValue('Draft question')
    fireEvent.click(governance)
    expect(screen.getByRole('button', {name: 'Model Performance'})).toHaveAttribute('aria-current', 'page')
  })
  it('opens the admin employee workspace and distinct company placeholder', async () => {
    setup()
    await screen.findByRole('option', {name: /HR persona/})
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target: {value: '1'}})
    expect(await screen.findByRole('heading', {name: 'All employees'})).toBeVisible()
    fireEvent.click(await screen.findByRole('button', {name: /Report 7/}))
    expect(await screen.findByRole('heading', {name: 'Report 7'})).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: 'Company Overview'}))
    expect(screen.getByText('Company-wide summaries are a work in progress.')).toBeVisible()
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target: {value: '69'}})
    expect(await screen.findByText('Your demo identity is selected.')).toBeVisible()
    expect(screen.queryByRole('heading', {name: 'Report 7'})).not.toBeInTheDocument()
  })
  it('opens the selected employee’s Tasks category from Delivery Reliability', async () => {
    setup()
    await screen.findByRole('option', {name: /Manager persona/})
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target: {value: '60'}})
    fireEvent.click(await screen.findByRole('button', {name: /Report 7/}))
    const taskLink = await screen.findByRole('button', {name: '0 completed tasks due this year'})
    const bundle = {
      employee: employee(7),
      records: [
        {record_id: 'project_tasks:4', category: 'tasks', title: 'Pending assignment', status: 'In Progress', fields: {}},
        {record_id: 'employee_goals:1', category: 'goals', title: 'Recorded goal', status: 'In Progress', fields: {}},
      ],
      counts: {tasks: 1, goals: 1}, gaps: [],
    }
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify(bundle)))
    fireEvent.click(taskLink)
    const tasks = await screen.findByRole('button', {name: 'Tasks 1'})
    expect(tasks).toHaveAttribute('aria-pressed', 'true')
    expect(tasks).toHaveFocus()
    expect(screen.getByRole('button', {name: 'Records & Documents'})).toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('Pending assignment')).toBeVisible()
    expect(screen.queryByText('Recorded goal')).not.toBeInTheDocument()
    expect(vi.mocked(fetch).mock.calls.at(-1)?.[0]).toBe('/api/manager/reports/7/record')
    fireEvent.click(await screen.findByRole('button', {name: /Report 8/}))
    await screen.findByRole('heading', {name: 'Report 8'})
    fireEvent.click(screen.getByRole('button', {name: 'Records & Documents'}))
    expect(await screen.findByRole('button', {name: 'All Records 1'})).toHaveAttribute('aria-pressed', 'true')
  })
  it('exposes selected report/view state and filters only loaded reports', async () => {
    setup()
    await screen.findByRole('option', { name: /Manager persona/ })
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), { target: { value: '60' } })
    const report = await screen.findByRole('button', { name: /Report 7/ })
    const context = within(screen.getByRole('region', {name: 'Branch Operations'}))
    expect(context.getByText('Viridian Financial Group')).toBeVisible()
    expect(context.getByRole('combobox', {name: 'Sign in or switch demo persona'})).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Branch Operations' })).toBeVisible()
    expect(screen.getByText('Retail Banking')).toBeVisible()
    expect(report).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(report)
    await screen.findByRole('heading', { name: 'Report 7' })
    expect(screen.getByRole('heading', { name: 'Branch Operations' })).toBeVisible()
    expect(report).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Overview' })).toHaveAttribute('aria-current', 'page')
    fireEvent.change(screen.getByLabelText('Find in loaded reports'), { target: { value: 'Report 8' } })
    expect(screen.queryByRole('button', { name: /Report 7/ })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Report 7' })).toBeVisible()
    expect(screen.getByRole('button', { name: /Report 8/ })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Records & Documents' }))
    expect(screen.getByRole('button', { name: 'Records & Documents' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('button', { name: 'Overview' })).not.toHaveAttribute('aria-current')
    const reportsToggle = screen.getByRole('button', { name: 'Hide direct reports', expanded: true })
    reportsToggle.focus()
    fireEvent.click(reportsToggle)
    expect(reportsToggle).toHaveFocus()
    expect(screen.queryByRole('button', { name: /Report 8/ })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Report 7' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Records & Documents' })).toHaveAttribute('aria-current', 'page')
    fireEvent.click(screen.getByRole('button', { name: 'Show direct reports', expanded: false }))
    expect(reportsToggle).toHaveFocus()
    expect(screen.getByLabelText('Find in loaded reports')).toHaveValue('Report 8')
    expect(screen.getByRole('button', { name: /Report 8/ })).toBeVisible()
    fireEvent.change(screen.getByLabelText('Find in loaded reports'), { target: { value: 'No such report' } })
    expect(screen.getByText('No matching reports in this page.')).toBeVisible()
  })
  it('resizes the review drawer independently and restores its minimum width on open', async () => {
    setup()
    await screen.findByRole('option', {name: /Manager persona/})
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target: {value: '60'}})
    fireEvent.click(await screen.findByRole('button', {name: /Report 7/}))
    const launcher = await screen.findByRole('button', {name: 'Ask about Report'})
    fireEvent.click(launcher)
    const panel = screen.getByRole('dialog', {name: /Review assistant/})
    const handle = within(panel).getByRole('separator', {name: 'Review assistant width'})
    handle.setPointerCapture = vi.fn()
    handle.hasPointerCapture = () => true
    fireEvent.pointerDown(handle, {pointerId: 1, isPrimary: true, button: 0, clientX: window.innerWidth * 0.75})
    expect(handle.setPointerCapture).toHaveBeenCalledWith(1)
    fireEvent.pointerMove(handle, {pointerId: 1, clientX: window.innerWidth * 0.5})
    expect(panel.style.width).toBe('50vw')
    expect(panel.closest<HTMLElement>('.app-shell')?.style.getPropertyValue('--review-width')).toBe('25vw')
    fireEvent.pointerMove(handle, {pointerId: 1, clientX: window.innerWidth})
    expect(panel.style.width).toBe('25vw')
    fireEvent.keyDown(handle, {key: 'ArrowLeft'})
    expect(panel.style.width).toBe('26vw')
    fireEvent.click(within(panel).getByRole('button', {name: 'Close chat'}))
    fireEvent.click(launcher)
    expect(panel.style.width).toBe('25vw')
  })
  it('integrates work records, group engagement and preparation history with drawer selection', async () => {
    setup()
    await screen.findByRole('option', {name:/Manager persona/})
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target:{value:'60'}})
    fireEvent.click(await screen.findByRole('button',{name:/Report 7/}))
    await screen.findByRole('heading',{name:'Report 7'})
    fireEvent.click(screen.getByRole('button',{name:'Records & Documents'}))
    fireEvent.click(await screen.findByText('Recorded goal'))
    expect(await screen.findByText('Source goal')).toBeVisible()
    fireEvent.click(screen.getByRole('button',{name:'Close document'}))
    fireEvent.click(screen.getByRole('button',{name:'Team Overview'}))
    expect(await screen.findByText('No accessible survey results are recorded.')).toBeVisible()
    expect(screen.queryByRole('heading',{name:'Direct reports'})).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button',{name:'Employees'}))
    fireEvent.click(screen.getByRole('button',{name:'Overview'}))
    fireEvent.click(screen.getByRole('button', {name: 'Ask about Report'}))
    fireEvent.click(screen.getByRole('button', {name:'Locate support needs'}))
    await screen.findByRole('button', {name:'Open review brief'})
    fireEvent.click(screen.getByRole('button', {name:'Send question'}))
    await screen.findByText('Session answers (1)')
    fireEvent.click(screen.getByRole('button', {name:'Show direct reports'}))
    fireEvent.click(screen.getByRole('button',{name:/Report 8/}))
    await screen.findByRole('heading',{name:'Report 8'})
    expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
    expect(screen.queryByText('Preparation for this report.')).not.toBeInTheDocument()
  })
  it('opens team analytics before employee selection and retains independent view state without refetching', async () => {
    setup('openai', {groups:[{group_id:1,group_name:'Company',group_type:'Company'},{group_id:2,group_name:'Branch',group_type:'Team'}],surveys:[{survey_id:1,reporting_period:'Wave A'},{survey_id:2,reporting_period:'Wave B'}],results:[],scope_note:'Aggregate context, never individual performance',truncated:false})
    await screen.findByRole('option', {name:/Manager persona/})
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target:{value:'60'}})
    fireEvent.click(await screen.findByRole('button',{name:'Team Overview'}))
    expect(await screen.findByRole('heading',{name:'Team Performance & Engagement'})).toBeVisible()
    expect(screen.getByRole('button',{name:'Team Overview'})).toHaveAttribute('aria-current','page')
    expect(screen.queryByRole('heading',{name:'Direct reports'})).not.toBeInTheDocument()
    expect(screen.queryByRole('navigation',{name:'Employee view'})).not.toBeInTheDocument()
    expect(vi.mocked(fetch).mock.calls.some(([path])=>String(path).endsWith('/dashboard'))).toBe(false)
    expect(screen.getByLabelText('Group')).toHaveValue('2')
    fireEvent.change(screen.getByLabelText('Group'),{target:{value:'1'}})
    fireEvent.change(screen.getByLabelText('Survey wave'),{target:{value:'2'}})
    fireEvent.click(screen.getByRole('button',{name:'Employees'}))
    fireEvent.click(await screen.findByRole('button',{name:/Report 7/}))
    await screen.findByRole('heading',{name:'Review History'})
    expect(within(screen.getByRole('navigation', {name: 'Employee view'})).getByRole('button', {name: 'Overview'})).toHaveAttribute('aria-current', 'page')
    fireEvent.click(screen.getByRole('button', {name: 'Ask about Report'}))
    fireEvent.change(screen.getByLabelText('Your question or draft thoughts'),{target:{value:'Keep this question'}})
    const count=vi.mocked(fetch).mock.calls.length
    fireEvent.click(screen.getByRole('button',{name:'Team Overview'}))
    expect(screen.getByLabelText('Group')).toHaveValue('1')
    expect(screen.getByLabelText('Survey wave')).toHaveValue('2')
    expect(screen.queryByRole('heading',{name:'Report 7'})).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button',{name:'Employees'}))
    expect(screen.getByRole('dialog',{name:'Review assistant for Report 7'})).toBeVisible()
    expect(screen.getByRole('button',{name:'Overview'})).toHaveAttribute('aria-current','page')
    expect(screen.getByLabelText('Your question or draft thoughts')).toHaveValue('Keep this question')
    expect(vi.mocked(fetch).mock.calls).toHaveLength(count)
    fireEvent.click(screen.getByRole('button', {name:'Show direct reports'}))
    fireEvent.click(screen.getByRole('button',{name:/Report 8/}))
    await screen.findByRole('heading',{name:'Report 8'})
    fireEvent.click(screen.getByRole('button',{name:'Team Overview'}))
    expect(screen.getByLabelText('Group')).toHaveValue('1')
    expect(screen.getByLabelText('Survey wave')).toHaveValue('2')
    const engagementCalls=vi.mocked(fetch).mock.calls.filter(([path])=>String(path).endsWith('/engagement'))
    expect(engagementCalls).toHaveLength(1)
    expect(engagementCalls[0][0]).toBe('/api/manager/engagement')
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}),{target:{value:'69'}})
    await screen.findByText('Your demo identity is selected.')
    expect(screen.queryByRole('button',{name:'Team Overview'})).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}),{target:{value:'60'}})
    expect(await screen.findByRole('button',{name:'Employees'})).toHaveAttribute('aria-current','page')
    expect(screen.queryByRole('heading',{name:'Report 8'})).not.toBeInTheDocument()
  })
  it('opens review chat from Records and retains the session across tab changes', async () => {
    setup()
    await screen.findByRole('option', {name: /Manager persona/})
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target: {value: '60'}})
    fireEvent.click(await screen.findByRole('button', {name: /Report 7/}))
    await screen.findByRole('heading', {name: 'Review History'})
    const launcher = screen.getByRole('button', {name: 'Ask about Report'})
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.click(launcher)
    expect(screen.getByRole('button', {name: 'Show direct reports'})).toBeVisible()
    fireEvent.keyDown(document, {key: 'Escape'})
    expect(launcher).toHaveFocus()
    fireEvent.click(screen.getByRole('button', {name: 'Show direct reports'}))
    fireEvent.click(screen.getByRole('button', {name: 'Records & Documents'}))
    expect(launcher).toBeVisible()
    fireEvent.click(launcher)
    expect(screen.getByRole('button', {name: 'Show direct reports'})).toBeVisible()
    expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/conversation'))).toHaveLength(0)
    await waitFor(() => expect(screen.getByLabelText('Your question or draft thoughts')).toHaveFocus())
    expect(launcher).not.toBeVisible()
    expect(screen.queryByRole('button', {name:'Draft Prep Document'})).toBeNull()
    expect(screen.getByRole('button', {name:'Send question'})).toBeDisabled()
    fireEvent.click(screen.getByRole('button', {name:'Locate support needs'}))
    fireEvent.click(screen.getByRole('button', {name:'Send question'}))
    await screen.findByText('Session answers (1)')
    expect(screen.queryByRole('heading', {name:'Draft report'})).toBeNull()
    fireEvent.click(screen.getByRole('button', {name: 'Records & Documents'}))
    fireEvent.click(launcher)
    await waitFor(() => expect(screen.getByLabelText('Your question or draft thoughts')).toHaveFocus())
    expect(screen.getByText('Session answers (1)')).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name:'Close chat'}))
    expect(launcher).toHaveFocus()
  })
  it.each([false, true])('submits only the edited drawer question with beta set to %s', async beta => {
    setup('openai', undefined, beta)
    const mock = vi.mocked(fetch)
    const original = mock.getMockImplementation()!
    mock.mockImplementation(async (url, options) =>
      url === starterPath(7) ? Response.json({questions: preparedQuestions}) : original(url, options))
    await screen.findByRole('option', {name: /Manager persona/})
    fireEvent.change(screen.getByRole('combobox', {name:'Sign in or switch demo persona'}), {target:{value:'60'}})
    fireEvent.click(await screen.findByRole('button', {name:/Report 7/}))
    const launcher = await screen.findByRole('button', {name:'Ask about Report'})
    fireEvent.click(launcher)
    const field = screen.getByRole('textbox', {name:'Your question or draft thoughts'})
    for (const [label, prompt] of [
      ...preparedQuestions.map(question => [question, question]),
      ['Locate support needs', SUPPORT_SHORTCUT],
      ['Blocked tasks', 'What is blocking her open tasks?'],
    ]) {
      fireEvent.click(await screen.findByRole('button', {name:label}))
      expect(field).toHaveValue(prompt)
      expect(field).toHaveFocus()
    }
    fireEvent.click(screen.getByRole('button', {name: preparedQuestions[1]}))
    if (beta) fireEvent.click(screen.getByRole('switch', {name:'Use Q12 context'}))
    fireEvent.change(field, {target:{value:'Which recorded goals should we discuss?'}})
    fireEvent.click(screen.getByRole('button', {name:'Close chat'}))
    fireEvent.click(launcher)
    if (beta) expect(screen.getByRole('switch', {name:'Use Q12 context'})).not.toBeChecked()
    const requests = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/conversation'))
    expect(requests()).toHaveLength(0)
    await screen.findByRole('button', {name: preparedQuestions[1]})
    expect(field).toHaveValue('Which recorded goals should we discuss?')
    await screen.findByRole('button', {name:'Open review brief'})
    if (beta) {
      expect(fireEvent.keyDown(field, {key: 'Enter', shiftKey: true})).toBe(true)
      expect(requests()).toHaveLength(0)
      expect(fireEvent.keyDown(field, {key: 'Enter'})).toBe(false)
    } else {
      fireEvent.click(screen.getByRole('button', {name:'Send question'}))
    }
    expect(field).toHaveValue('')
    await screen.findByText('Session answers (1)')
    fireEvent.keyDown(field, {key: 'Enter'})
    expect(requests()).toHaveLength(1)
    expect(requests()[0]).toMatchObject(['/api/manager/reports/7/conversation', {
      method: 'POST',
      body: JSON.stringify({question: 'Which recorded goals should we discuss?', ...(beta ? {q12_context: false} : {})}),
    }])
    const [url, options] = requests()[0]
    expect(url).toBe('/api/manager/reports/7/conversation')
    expect(options?.headers).toMatchObject({'X-Demo-Employee-Id':'60'})
    expect(JSON.parse(String(options?.body))).toEqual({question:'Which recorded goals should we discuss?', ...(beta && {q12_context:false})})
  })
  it('clears a failed assistant request on retry', async () => {
    setup()
    await screen.findByRole('option', { name: /Manager persona/ })
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), { target: { value: '60' } })
    fireEvent.click(await screen.findByRole('button', { name: /Report 7/ }))
    await screen.findByRole('heading', { name: 'Report 7' })
    const message = 'The AI assistant could not connect to the language model. No AI response was generated. Please try again.'
    await screen.findByRole('heading',{name:'Review History'})
    fireEvent.click(screen.getByRole('button', {name: 'Ask about Report'}))
    fireEvent.click(screen.getByRole('button', {name:'Locate support needs'}))
    await screen.findByRole('button', {name:'Open review brief'})
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: 'assistant_unavailable', message } }), { status: 503 }))
    fireEvent.click(screen.getByRole('button', { name: 'Send question' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
    expect(screen.queryByText(/Session answers/)).not.toBeInTheDocument()
    expect(screen.queryByText('Conversation preparation')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Send question' }))
    expect(await screen.findByText('Session answers (1)')).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
  it('shows an explicit failure when a language model connection is not enabled', async () => {
    setup('simulated')
    await screen.findByRole('option', { name: /Manager persona/ })
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), { target: { value: '60' } })
    fireEvent.click(await screen.findByRole('button', { name: /Report 7/ }))
    await screen.findByRole('heading', { name: 'Report 7' })
    const message = 'The AI assistant is unavailable because a language model connection is not configured or enabled. Your question was not sent. Please contact the demo administrator.'
    await screen.findByRole('heading',{name:'Review History'})
    fireEvent.click(screen.getByRole('button', {name: 'Ask about Report'}))
    fireEvent.click(screen.getByRole('button', {name:'Locate support needs'}))
    await screen.findByRole('button', {name:'Open review brief'})
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: 'assistant_unavailable', message } }), { status: 503 }))
    fireEvent.click(screen.getByRole('button', { name: 'Send question' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
    expect(screen.queryByText(/Session answers/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Your question or draft thoughts')).toHaveValue(SUPPORT_SHORTCUT)
    expect(screen.getByRole('button', { name: 'Send question' })).toBeEnabled()
  })
  it.each(['report', 'persona'])('shows pending request and ignores a late response after changing %s', async scope => {
    setup()
    await screen.findByRole('option', { name: /Manager persona/ })
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), { target: { value: '60' } })
    fireEvent.click(await screen.findByRole('button', { name: /Report 7/ }))
    await screen.findByRole('heading', { name: 'Report 7' })
    await screen.findByRole('heading', {name: 'Review History'})
    fireEvent.click(screen.getByRole('button', {name: 'Ask about Report'}))
    fireEvent.click(screen.getByRole('button', {name:'Locate support needs'}))
    await screen.findByRole('button', {name:'Open review brief'})
    let finish!: (response: Response) => void
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    fireEvent.click(screen.getByRole('button', { name: 'Send question' }))
    expect(screen.getByText('Request sent; waiting for the assistant…')).toBeVisible()
    if (scope === 'report') {
      fireEvent.click(screen.getByRole('button', {name:'Show direct reports'}))
      fireEvent.click(screen.getByRole('button', { name: /Report 8/ }))
      await screen.findByRole('heading', { name: 'Report 8' })
    } else {
      fireEvent.change(screen.getByRole('combobox', {name:'Sign in or switch demo persona'}), {target:{value:'69'}})
      await screen.findByText('Your demo identity is selected.')
      expect(screen.queryByRole('button', {name:'Ask about Report'})).toBeNull()
    }
    expect(screen.queryByRole('dialog')).toBeNull()
    const pending = vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith('/conversation'))
    expect(pending?.[1]?.signal?.aborted).toBe(true)
    finish(new Response(JSON.stringify({ mode: 'openai', content: { answer: 'Late response', discussion_questions: [], data_gaps: [], cited_record_ids: [] }, sources: [] }), { status: 200 }))
    await waitFor(() => expect(screen.queryByText('Late response')).not.toBeInTheDocument())
    expect(screen.queryByText('Request sent; waiting for the assistant…')).not.toBeInTheDocument()
  })
  it('selects persona and report, renders evidence and an answer, clears on subject/persona change', async () => {
    setup()
    await screen.findByRole('option', { name: /Manager persona/ })
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), { target: { value: '60' } })
    fireEvent.click(await screen.findByRole('button', { name: /Report 7/ }))
    await screen.findByRole('heading', { name: 'Report 7' })
    expect(screen.queryByRole('button',{name:/Review preparation/})).not.toBeInTheDocument()
    expect(screen.queryByText('Existing task and training summary')).not.toBeInTheDocument()
    await screen.findByRole('heading', {name: 'Review History'})
    fireEvent.click(screen.getByRole('button', {name: 'Ask about Report'}))
    expect(screen.getAllByRole('textbox')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Locate support needs' }))
    expect(screen.getByLabelText('Your question or draft thoughts')).toHaveValue(SUPPORT_SHORTCUT)
    await screen.findByRole('button', {name:'Open review brief'})
    fireEvent.click(screen.getByRole('button', { name: 'Send question' }))
    expect(await screen.findByText('Session answers (1)')).toBeVisible()
    expect(within(document.querySelector('.answer') as HTMLElement).getByText('Preparation for this report.')).toBeVisible()
    expect(screen.queryByText('Conversation preparation')).not.toBeInTheDocument()
    expect(vi.mocked(fetch).mock.calls.find(([path]) => String(path).endsWith('/conversation'))?.[1]?.body).toBe(JSON.stringify({ question: SUPPORT_SHORTCUT }))
    expect(vi.mocked(fetch).mock.calls.some(([path]) => String(path).endsWith('/chat'))).toBe(false)
    fireEvent.click(screen.getByRole('button', {name:'Show direct reports'}))
    fireEvent.click(screen.getByRole('button', { name: /Report 8/ }))
    await screen.findByRole('heading', { name: 'Report 8' })
    expect(screen.queryByText('Session answers (1)')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Report 8/ }))
    expect(screen.getByRole('heading', { name: 'Report 8' })).toBeVisible()
    fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), { target: { value: '69' } })
    expect(screen.queryByRole('heading', { name: 'Report 8' })).not.toBeInTheDocument()
    expect(await screen.findByText('Your demo identity is selected.')).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Direct reports' })).not.toBeInTheDocument()
  })
  it('shows Sign out as decorative text while the picker switches personas', async () => {
    setup()
    await screen.findByRole('option', {name: /Manager persona/})
    const picker = screen.getByRole('combobox', {name: 'Sign in or switch demo persona'})
    expect(picker).toHaveDisplayValue('Sign in')
    fireEvent.change(picker, {target: {value: '60'}})
    await screen.findByRole('heading', {name: 'Direct reports'})
    expect(picker).toHaveDisplayValue('Manager persona · Manager')
    expect(screen.getByText('Manager persona', {selector: '.persona-caption strong'})).toBeVisible()
    expect(screen.getByText('Manager', {selector: '.persona-caption small'})).toBeVisible()
    expect(screen.getByText('Mp', {selector: '.persona-avatar'})).toBeVisible()
    const label = screen.getByText('Sign out')
    expect(label).toBeVisible()
    expect(label.closest('[aria-hidden="true"]')).toBeInTheDocument()
    expect(screen.queryByRole('button', {name: 'Sign out'})).not.toBeInTheDocument()
    fireEvent.change(picker, {target: {value: '69'}})
    expect(await screen.findByText('Employee persona', {selector: '.persona-caption strong'})).toBeVisible()
    expect(localStorage.getItem('demo.employee_id')).toBe('69')
  })
})

it.each([0, 1])('opens the scoped goals filter from the demo banner with %i goal documents', async count => {
  setup()
  await screen.findByRole('option', {name: /Manager persona/})
  fireEvent.change(screen.getByRole('combobox', {name: 'Sign in or switch demo persona'}), {target: {value: '60'}})
  fireEvent.click(await screen.findByRole('button', {name: /Report 7/}))
  await screen.findByRole('button', {name:'See goals'})
  expect(screen.getByText('No goal is set for Q4 2026 yet.')).toBeVisible()
  if (!count) vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({
    employee:employee(7),records:[],counts:{goals:0},gaps:[],
  })))
  fireEvent.click(screen.getByRole('button', {name:'See goals'}))
  const filter = await screen.findByRole('button', {name:`Goals ${count}`})
  expect(filter).toHaveFocus()
  expect(filter).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByRole('button', {name:'Records & Documents'})).toHaveAttribute('aria-current', 'page')
  expect(vi.mocked(fetch).mock.calls.at(-1)?.[0]).toBe('/api/manager/reports/7/record')
  if (count) {
    fireEvent.click(screen.getByText('Recorded goal'))
    expect(await screen.findByText('Source goal')).toBeVisible()
  } else expect(screen.getByText('No records available')).toBeVisible()
})

it('opens each agenda source in the selected report’s document viewer', async () => {
  setup()
  const sources = [
    {key:'agenda-praise', label:'Praise', record_id:'project_tasks:4', title:'Check the branch examples', category:'tasks'},
    {key:'agenda-fix', label:'Fix together', record_id:'project_tasks:5', title:'Prepare the handoff', category:'tasks'},
    {key:'agenda-support', label:'Requested support', record_id:'self_assessments:4', title:'2026-Q3', category:'self_assessments'},
  ]
  const originalFetch = vi.mocked(fetch).getMockImplementation()!
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const path = String(input)
    if (path.endsWith('/7/insights/agenda')) return Response.json({
      manager_id:60, employee_id:7, can_view_goals:true,
      narratives:Object.fromEntries(sources.map(s => [s.key, {record_id:s.record_id, narrative:s.title,
        source:s.category === 'tasks' ? 'Task' : 'Self-assessment', period:'2026-Q3'}])),
    })
    if (path.endsWith('/7/record')) return Response.json({employee:employee(7),
      records:sources.map(s => ({...s, fields:{}, status:null, date:null})), counts:{tasks:2,self_assessments:1}, gaps:[]})
    return originalFetch(input, init)
  })
  await screen.findByRole('option', {name:/Manager persona/})
  fireEvent.change(screen.getByRole('combobox', {name:'Sign in or switch demo persona'}), {target:{value:'60'}})
  fireEvent.click(await screen.findByRole('button', {name:/Report 7/}))
  for (const source of sources) {
    fireEvent.click(await screen.findByRole('button', {name:new RegExp('Open ' + source.label + ' source')}))
    expect(await screen.findByRole('dialog', {name:source.title})).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name:'Close document'}))
    fireEvent.click(screen.getByRole('button', {name:'Overview'}))
  }
})

const briefRoot = '/api/manager/reports/7/review-sessions'
function fixtureBrief(year = 2026) {
  return {employee_id:7, manager_id:60, period:{year}, review_session_id:`s${year}`, brief_id:`b${year}`, state:'draft',
    evidence:[] as {turn_id:string; candidate_id:string; entry_id:string}[]}
}
function reply(turn: string, alpha = false) {
  return {mode:alpha ? 'alpha' : 'openai', content:{answer:'Recorded context', discussion_questions:[], data_gaps:[], cited_record_ids:[]}, sources:[],
    turn_id:turn, candidates:['one','two'].map(id => ({turn_id:turn, candidate_id:id, type:'supporting_observation',
      original_text:`Observation ${id}`, sources:[{record_id:'project_tasks:4',label:'Task 4',coverage_role:'sample'}],
      claim_scope:{level:'employee',period:'All time'}}))}
}
async function openForReview(records = false) {
  await screen.findByRole('option', {name:/Manager persona/})
  fireEvent.change(screen.getByLabelText('Sign in or switch demo persona'),{target:{value:'60'}})
  fireEvent.click(await screen.findByRole('button',{name:/Report 7/}))
  await screen.findByRole('heading',{name:'Review History'})
  if (records) fireEvent.click(screen.getByRole('button',{name:'Records & Documents'}))
  fireEvent.click(screen.getByRole('button',{name:'Ask about Report'}))
}
function askInDrawer() {
  fireEvent.click(screen.getByRole('button',{name:'Locate support needs'}))
  fireEvent.click(screen.getByRole('button',{name:'Send question'}))
}
const briefCount = (n:number) => screen.findByText(`Saved evidence · ${n}`)
const reviewButton = (name:string) => screen.getByRole('button',{name})
const addButton = 'Add to Review Brief'

describe('prepared conversation starters', () => {
  it('reads placeholders only on drawer opens and never submits on open or reopen', async () => {
    setup()
    const requests = vi.mocked(fetch).mock.calls
    const reads = () => requests.filter(([url]) => url === starterPath(7))
    expect(reads()).toHaveLength(0)
    await openForReview()
    const placeholders = screen.getAllByText('Question unavailable')
    expect(placeholders).toHaveLength(2)
    for (const slot of placeholders) {
      expect(slot.tagName).toBe('P')
      expect(slot).not.toHaveAttribute('tabindex')
    }
    expect(screen.getByRole('heading', {name: 'Conversation starters'})).toBeVisible()
    expect(reads()).toHaveLength(1)
    fireEvent.click(reviewButton('Close chat'))
    fireEvent.click(reviewButton('Ask about Report'))
    expect(reads()).toHaveLength(2)
    for (const [, options] of reads()) {
      expect(options).toMatchObject({method: 'GET', headers: {'X-Demo-Employee-Id': '60'}})
    }
    expect(requests.some(([url]) => String(url).endsWith('/conversation'))).toBe(false)
  })

  it('clears a previously selected starter after access is revoked on reopen', async () => {
    setup()
    const mock = vi.mocked(fetch)
    const original = mock.getMockImplementation()!
    let denied = false
    mock.mockImplementation(async (url, options) =>
      url !== starterPath(7) ? original(url, options)
        : denied ? Response.json({}, {status: 403}) : Response.json({questions: preparedQuestions}))
    await openForReview()
    fireEvent.click(await screen.findByRole('button', {name: preparedQuestions[0]}))
    expect(screen.getByRole('textbox')).toHaveValue(preparedQuestions[0])
    fireEvent.click(reviewButton('Close chat'))
    denied = true
    fireEvent.click(reviewButton('Ask about Report'))
    expect(screen.getAllByText('Question unavailable')).toHaveLength(2)
    expect(screen.getByRole('textbox')).toHaveValue('')
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue(''))
    for (const question of preparedQuestions) expect(screen.queryByText(question)).toBeNull()
    expect(mock.mock.calls.some(([url]) => String(url).endsWith('/conversation'))).toBe(false)
  })

  it.each(['report', 'persona'])('discards a late prepared pair after switching %s', async scope => {
    setup()
    const mock = vi.mocked(fetch)
    const original = mock.getMockImplementation()!
    let finish!: (response: Response) => void
    mock.mockImplementation(async (url, options) =>
      url === starterPath(7) ? new Promise(resolve => { finish = resolve }) : original(url, options))
    await openForReview()
    expect(screen.getAllByText('Question unavailable')).toHaveLength(2)
    if (scope === 'report') {
      fireEvent.click(reviewButton('Show direct reports'))
      fireEvent.click(screen.getByRole('button', {name: /Report 8/}))
      fireEvent.click(await screen.findByRole('button', {name: 'Ask about Report'}))
      expect(screen.getAllByText('Question unavailable')).toHaveLength(2)
    } else {
      fireEvent.change(screen.getByLabelText('Sign in or switch demo persona'), {target: {value: '69'}})
      await screen.findByText('Your demo identity is selected.')
    }
    expect(mock.mock.calls.find(([url]) => url === starterPath(7))?.[1]?.signal?.aborted).toBe(true)
    await act(async () => finish(Response.json({questions: preparedQuestions})))
    for (const question of preparedQuestions) expect(screen.queryByRole('button', {name: question})).toBeNull()
  })
})

it('opens matching chat citations in Records & Documents or Team Overview and keeps unavailable records in chat', async () => {
  setup('openai', undefined, true)
  const mock = vi.mocked(fetch)
  const original = mock.getMockImplementation()!
  const record = {status: null, date: null}
  const review = {...record, record_id: 'performance_reviews:10', category: 'reviews', title: '2026 performance review', fields: {comments_comm: 'Document comment'}}
  const assessment = {...record, record_id: 'self_assessments:17', category: 'self_assessments', title: '2026 self-assessment', fields: {requested_support: 'Document support'}}
  const sources = [
    {...review, record_id: `${review.record_id}:comments_comm:0:8`, category: 'performance_reviews', fields: {row_id: review.record_id, snippet: 'Document'}},
    assessment,
    {...record, record_id: 'performance_reviews:99', category: 'performance_reviews', title: 'Unavailable review', fields: {owner: 'peer'}},
    {...record, record_id: 'manager_notes:1:observation_text:0:15', category: 'manager_notes', title: 'Manager note', fields: {row_id: 'manager_notes:1', snippet: 'Manager excerpt'}},
    {...record, record_id: 'q12_results:survey=1:group=2:question=Q01', category: 'q12_results', title: 'Group survey', fields: {}},
  ]
  const ids = sources.map(source => source.record_id)
  mock.mockImplementation((url, options) => {
    const path = String(url)
    if (path === '/api/manager/reports/7/record') {
      expect((options?.headers as Record<string, string>)['X-Demo-Employee-Id']).toBe('60')
      return Promise.resolve(Response.json({employee: employee(7), records: [review, assessment], counts: {reviews: 1, self_assessments: 1}, gaps: []}))
    }
    if (path.endsWith('/conversation')) return Promise.resolve(Response.json({
      ...reply('citations', true), candidates: [], sources,
      components: [{kind: 'mixed', text: 'Recorded findings.', result_ids: [], source_ids: ids}],
    }))
    return original(url, options)
  })
  await openForReview()
  await briefCount(0)
  askInDrawer()
  const citation = async (number: number) => {
    const finding = (await screen.findByText('Recorded findings.')).closest('section')!
    return within(finding).getByRole('button', {name: new RegExp(`^Source ${number}:`)})
  }
  const recordsRequests = () => mock.mock.calls.filter(([path]) => String(path).endsWith('/record'))

  for (const [index, document] of [review, assessment].entries()) {
    fireEvent.click(await citation(index + 1))
    const viewer = await screen.findByRole('dialog', {name: document.title})
    expect(viewer).toHaveFocus()
    expect(screen.getByRole('button', {name: 'Records & Documents'})).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByRole('dialog', {name: /Review assistant/})).toBeNull()
    expect(recordsRequests()).toHaveLength(index + 1)
    fireEvent.click(within(viewer).getByRole('button', {name: 'Close document'}))
    fireEvent.click(reviewButton('Ask about Report'))
  }

  fireEvent.click(await citation(3))
  const fallback = await screen.findByRole('region', {name: 'Selected source'})
  expect(fallback).toHaveTextContent('Unavailable review')
  expect(recordsRequests()).toHaveLength(3)
  fireEvent.click(within(fallback).getByRole('button', {name: 'Close source'}))
  fireEvent.click(await citation(4))
  expect(screen.getByRole('region', {name: 'Selected source'})).toHaveTextContent('Manager excerpt')
  expect(recordsRequests()).toHaveLength(3)

  fireEvent.click(await citation(5))
  expect(await screen.findByRole('button', {name: 'Engagement (Q12)'})).toHaveAttribute('aria-pressed', 'true')
  expect(reviewButton('Team Overview')).toHaveAttribute('aria-current', 'page')
  expect(reviewButton('Team Overview')).toHaveFocus()
  expect(screen.queryByRole('dialog', {name: /Review assistant/})).toBeNull()
})

describe('review brief drawer', () => {
  it.each([false,true])('collects independently, reconciles writes and resumes from either launcher, beta %s',async beta => {
    setup('openai',undefined,beta)
    const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
    let doc = fixtureBrief(), turns = 0, adds = 0
    const writes: RequestInit[] = [], opens: RequestInit[] = [], chats: RequestInit[] = []
    mock.mockImplementation(async (url,options) => {
      const path = String(url), request = options!
      if (path === briefRoot) { opens.push(request); return Response.json(doc) }
      if (path.endsWith('/conversation')) { chats.push(request); return Response.json(reply(String(++turns),beta)) }
      if (path === briefRoot+'/s2026/briefs/b2026') return Response.json(doc)
      if (path.includes('/briefs/') && path.includes('/evidence')) {
        writes.push(request)
        if (request.method === 'POST') {
          if (++adds === 1) return Response.json({}, {status:503})
          doc = {...doc,evidence:[{...JSON.parse(String(request.body)),entry_id:'entry'}]}
          if (adds === 2) throw Error('Response lost')
        } else {
          expect(path.endsWith('/evidence/entry')).toBe(true)
          doc = {...doc,evidence:[]}
        }
        return Response.json(doc)
      }
      return original(url,options)
    })
    await openForReview(beta)
    await screen.findByText('Reviewing Jan 1 through Dec 31, 2026')
    expect(opens.map(r=>r.body)).toEqual(['{}'])
    expect(chats).toHaveLength(0)
    await briefCount(0)
    askInDrawer()
    const choices = await screen.findAllByRole('button',{name:addButton})
    expect(choices).toHaveLength(2)
    expect(chats[0].headers).toMatchObject({...opens[0].headers,'X-Review-Session-Id':'s2026','X-Review-Brief-Id':'b2026'})
    expect(writes).toHaveLength(0)
    fireEvent.click(choices[0]); fireEvent.click(choices[0])
    await screen.findByText(/change was not confirmed/)
    expect(writes).toHaveLength(1)
    fireEvent.click(choices[0])
    await briefCount(1)
    expect(writes.map(r => r.method)).toEqual(['POST', 'POST'])
    expect(writes.every(r => !new Headers(r.headers).has('If-Match'))).toBe(true)
    expect(JSON.parse(String(writes[0].body))).toEqual({turn_id:'1',candidate_id:'one'})
    expect(screen.getAllByRole('button',{name:addButton})).toHaveLength(1)
    fireEvent.click(reviewButton('Close chat'))
    fireEvent.click(reviewButton('Ask about Report'))
    await briefCount(1)
    expect(JSON.parse(String(opens[1].body))).toEqual({review_session_id:'s2026',brief_id:'b2026'})
    fireEvent.click(reviewButton('Undo'))
    await briefCount(0)
    expect(writes.at(-1)?.method).toBe('DELETE')
    fireEvent.click(screen.getAllByRole('button',{name:addButton})[0])
    await briefCount(1)
    askInDrawer()
    await screen.findByText('Session answers (2)')
    expect(within(document.querySelector('.answer') as HTMLElement).getAllByRole('button',{name:addButton})).toHaveLength(2)
    fireEvent.click(screen.getByText('Session answers (2)'))
    expect(reviewButton('Undo')).toBeVisible()
    fireEvent.click(reviewButton('Clear conversation'))
    await briefCount(1)
    expect(doc.evidence).toHaveLength(1)
  })

  it('keeps chat usable through temporary failure, access loss, replacement and approval',async () => {
    setup()
    const mock=vi.mocked(fetch), original=mock.getMockImplementation()!
    let doc=fixtureBrief(), opens=0
    mock.mockImplementation(async (url,options) => {
      const path=String(url)
      if (path===briefRoot) {
        opens++
        if (opens===1) return Response.json({}, {status:503})
        if (opens===3) return Response.json({}, {status:404})
        if (opens===4) {
          expect(JSON.parse(String(options?.body))).toEqual({})
          doc={...fixtureBrief(),brief_id:'replacement',review_session_id:'new-session'}
        }
        if (opens===5) return Response.json({}, {status:403})
        return Response.json(doc)
      }
      if (path.endsWith('/conversation')) return Response.json(reply('t'))
      if (path.endsWith('/evidence')) { doc={...doc,state:'approved'}; return Response.json({}, {status:409}) }
      if (path.includes('/briefs/')) return Response.json(doc)
      return original(url,options)
    })
    await openForReview()
    fireEvent.click(await screen.findByRole('button',{name:'Retry brief'}))
    await briefCount(0)
    askInDrawer()
    fireEvent.click((await screen.findAllByRole('button',{name:addButton}))[0])
    await screen.findByText(/Saved evidence · 0 · Approved/)
    expect(screen.queryByRole('button',{name:addButton})).toBeNull()
    const reopen=()=>{fireEvent.click(reviewButton('Close chat')); fireEvent.click(reviewButton('Ask about Report'))}
    reopen()
    await screen.findByRole('button',{name:'Start new brief'})
    expect(opens).toBe(3)
    expect(screen.getByText(/Count unavailable/)).toBeVisible()
    fireEvent.click(reviewButton('Start new brief'))
    await briefCount(0)
    expect(screen.queryByRole('button',{name:addButton})).toBeNull()
    expect(screen.getByText('Session answers (1)')).toBeVisible()
    reopen()
    await screen.findByText('Brief access unavailable.')
    askInDrawer()
    await screen.findByText('Session answers (2)')
    expect(screen.queryByRole('button',{name:addButton})).toBeNull()
  })
})

it('discards late briefs, answers and writes across reports, then resumes the retained transcript', async () => {
  setup()
  const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
  const initial = fixtureBrief()
  let lateInit!: (r:Response)=>void, lateChat!: (r:Response)=>void, lateWrite!: (r:Response)=>void
  let askCount=0
  const openBodies: object[] = []
  mock.mockImplementation(async (url,options) => {
    const path=String(url)
    if (path===briefRoot) {
      openBodies.push(JSON.parse(String(options?.body)))
      return Response.json(initial)
    }
    if (path.endsWith('/review-sessions')) return new Promise(resolve => {lateInit=resolve})
    if (path.endsWith('/conversation')) {
      if (++askCount===2) return new Promise(resolve => {lateChat=resolve})
      return Response.json(reply('first'))
    }
    if (path.endsWith('/evidence')) return new Promise(resolve => {lateWrite=resolve})
    return original(url,options)
  })
  async function selectReport(id: number) {
    fireEvent.click(reviewButton('Show direct reports'))
    fireEvent.click(screen.getByRole('button',{name:new RegExp('Report '+id)}))
    fireEvent.click(await screen.findByRole('button',{name:'Ask about Report'}))
  }
  await openForReview()
  await briefCount(0)
  askInDrawer()
  fireEvent.click((await screen.findAllByRole('button',{name:addButton}))[0])
  askInDrawer()
  await selectReport(8)
  await screen.findByText('Opening brief…')
  expect(screen.queryByText('Session answers (1)')).toBeNull()
  await act(async () => {
    lateChat(Response.json(reply('late')))
    lateWrite(Response.json({...initial,evidence:[{entry_id:'wrong',turn_id:'first',candidate_id:'one'}]}))
  })
  expect(screen.queryByText(/Session answers/)).toBeNull()
  await selectReport(7)
  await briefCount(0)
  await act(async () => {lateInit(Response.json({...fixtureBrief(2025),employee_id:8}))})
  expect(screen.queryByText(/Dec 31, 2025/)).toBeNull()
  expect(screen.getByText('Session answers (1)')).toBeVisible()
  expect(screen.getAllByRole('button',{name:addButton})).toHaveLength(2)
  expect(openBodies.at(-1)).toEqual({brief_id:'b2026',review_session_id:'s2026'})
})

it('starts fresh after a persona switch or a new app instance', async () => {
  const secrets = new Set<string>()
  for (let tab=0;tab<2;tab++) {
    setup()
    await openForReview()
    await briefCount(0)
    const opens=()=>vi.mocked(fetch).mock.calls.filter(([path])=>String(path)===briefRoot)
    function checkFresh() {
      const request=opens().at(-1)![1]!
      const secret=(request.headers as Record<string,string>)['X-Review-Workspace']
      expect(secret).toMatch(/^[0-9a-f]{64}$/)
      expect(secrets.has(secret)).toBe(false)
      expect(request.body).toBe('{}')
      expect(JSON.stringify(localStorage)).not.toContain(secret)
      expect(JSON.stringify(sessionStorage)).not.toContain(secret)
      secrets.add(secret)
    }
    checkFresh()
    fireEvent.change(screen.getByLabelText('Sign in or switch demo persona'),{target:{value:'69'}})
    await screen.findByText('Your demo identity is selected.')
    await openForReview()
    await briefCount(0)
    checkFresh()
    cleanup()
  }
})

it('hides a revoked candidate after the exact brief confirms other items are still available', async () => {
  setup()
  const mock=vi.mocked(fetch), original=mock.getMockImplementation()!
  mock.mockImplementation(async (url,options) => {
    const path=String(url)
    if (path.endsWith('/conversation')) return Response.json(reply('t'))
    if (path.endsWith('/evidence')) return Response.json({}, {status:404})
    if (path===briefRoot || path.includes('/briefs/')) return Response.json(fixtureBrief())
    return original(url,options)
  })
  await openForReview()
  await briefCount(0)
  askInDrawer()
  fireEvent.click((await screen.findAllByRole('button',{name:addButton}))[0])
  await screen.findByText('This item is no longer available to collect.')
  expect(screen.queryByText('Observation one')).toBeNull()
  expect(screen.getByText('Observation two')).toBeVisible()
  expect(reviewButton(addButton)).toBeEnabled()
  await briefCount(0)
})

const briefPath = briefRoot + '/s2026/briefs/b2026'
const managerSections = [
  ['strengths', 'Strengths & Accomplishments'],
  ['development', 'Development Opportunities'],
  ['engagement', 'Engagement & Working Environment'],
  ['discussion', 'Meeting Discussion Guide'],
  ['goals', 'Goals & Follow-up Actions'],
] as const

function documentFixture(): ReviewBrief {
  const date = '2026-12-03'
  return {
    ...fixtureBrief(), state: 'draft', evidence: [],
    manager_id: 60, employee_label: 'Report 7', period: {year: 2026, start: '2026-01-01', end: '2026-12-31'},
    created_at: date + 'T14:00:00Z', updated_at: date + 'T14:00:00Z', approved_at: null,
    overview: {origin: 'deterministic', display_text: 'Stored overview display text.', original_text: 'Original overview text.',
      template_version: 'v1', as_of: date, metrics: []},
    sections: managerSections.map(([key, title]) => ({key, title, blocks: []})),
  }
}

function entryFixture(overrides: Partial<BriefEntry>): BriefEntry {
  return {
    entry_id: 'entry-1', turn_id: 'turn', candidate_id: 'one', type: 'performance_finding', subtype: null,
    origin: 'ai', display_text: 'Current task finding.', original_text: 'Original task finding.',
    duplicate_key: ['turn', 'one'], added_at: '2026-12-03T14:00:00Z', result_ids: ['result'], intended_section: 'strengths',
    claim_scope: {level: 'employee', employee_id: 7, period: 'Q3 2026', group_id: null, group_name: null, group_type: null,
      survey_id: null, wave: null, coverage_notes: 'Three assigned tasks'},
    sources: [{record_id: 'project_tasks:4', category: 'project_tasks', label: 'Task 4', period: 'September 2026', coverage_role: 'sample', locator: null}],
    ...overrides,
  }
}

const groupContext = 'Q12 group context · Branch Operations · Team · Wave Fall Wave · Coverage October 2026'
function groupEntryFixture(): BriefEntry {
  return entryFixture({entry_id: 'entry-2', candidate_id: 'two', type: 'engagement_insight',
    original_text: 'Original group finding.', display_text: 'Group engagement result.', intended_section: 'engagement',
    claim_scope: {level: 'group', employee_id: null, group_id: 3, group_name: 'Branch Operations', group_type: 'Team',
      survey_id: 4, wave: 'Fall Wave', period: 'October 2026', coverage_notes: '14 responses'},
    sources: [{record_id: 'q12_results:12', category: 'q12_results', label: 'Team survey',
      coverage_role: 'contributing', period: null, locator: null}]})
}

it('waits for the brief, collects a cited excerpt from its source preview, and restores the same turn', async () => {
  setup('openai', undefined, true)
  const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
  const insight = 'Recorded task is Complete.'
  const excerpts = ['First exact\nline break on 2026-06-30T23:30:00-05:00.', 'Second exact excerpt.', 'An ineligible excerpt.']
  const rows = excerpts.map((snippet, i) => {
    const start = i * 100, end = start + snippet.length
    return {record_id: `manager_notes:7:observation_text:${start}:${end}`, category: 'manager_notes',
      title: 'manager_notes / observation_text', status: null, date: null,
      fields: {snippet, field: 'observation_text', start, end, row_id: 'manager_notes:7'}}
  })
  const entries = [entryFixture({original_text: insight, display_text: insight}),
    ...excerpts.slice(0, 2).map((text, i) => entryFixture({
      entry_id: `passage-${i}`, candidate_id: `passage-${i}`, original_text: text, display_text: text,
      claim_scope: {...entryFixture({}).claim_scope, period: '2026-06-30T00:00:00',
        coverage_notes: 'Passage returned by bounded keyword search.'},
      sources: [{record_id: 'manager_notes:7', category: 'manager_notes', label: rows[i].title, coverage_role: 'contributing',
        period: '2026-06-30T00:00:00', locator: {field: 'observation_text', start: rows[i].fields.start, end: rows[i].fields.end}}],
    })),
    entryFixture({candidate_id: 'question', type: 'discussion_question', original_text: 'What support would help?', sources: []})]
  const written = {tool: 'evidence_search', operation: 'evidence_search', selection: {}, outcome: 'success',
    coverage: 'partial', gaps: [], source_ids: rows.map(row => row.record_id),
    payload: {kind: 'passages', records: rows, categories: []}}
  let doc = documentFixture()
  let finishOpening!: (response: Response) => void
  const writes: RequestInit[] = []
  mock.mockImplementation(async (url, options) => {
    const path = String(url)
    if (path === briefRoot) return new Promise(resolve => { finishOpening = resolve })
    if (path === briefPath) return Response.json(doc)
    if (path.endsWith('/conversation')) return Response.json({
      mode: 'alpha', partial: true, execution: [],
      content: {answer: 'Full flattened answer', discussion_questions: ['What support would help?'], data_gaps: [], cited_record_ids: []},
      sources: rows, turn_id: 'turn', candidates: entries,
      results: [{...written, result_id: 'written'}, {...written, result_id: 'repeat', source_ids: [rows[0].record_id],
        payload: {...written.payload, records: [rows[0]]}}],
      components: [{kind: 'records', text: insight, result_ids: [], source_ids: []}],
      evidence_anchors: {opening: {component_index: 0, candidate_id: 'one'}, passages:
        [['written', 0], ['written', 1], ['repeat', 0]].map(([result, index]) =>
          ({result_id: result, record_id: rows[Number(index)].record_id, candidate_id: `passage-${index}`}))},
    })
    if (path.startsWith(briefPath+'/evidence')) {
      const request = options!
      writes.push(request)
      const entry = request.method === 'POST'
        ? entries.find(e => e.candidate_id === JSON.parse(String(request.body)).candidate_id)!
        : doc.evidence.find(e => path.endsWith('/'+e.entry_id))!
      doc = {...doc, evidence: request.method === 'POST'
        ? [...doc.evidence, entry] : doc.evidence.filter(e => e !== entry)}
      return Response.json(doc)
    }
    return original(url, options)
  })
  await openForReview()
  fireEvent.click(reviewButton('Locate support needs'))
  expect(screen.getByText('Opening brief…')).toBeVisible()
  expect(reviewButton('Send question')).toBeDisabled()
  fireEvent.submit(reviewButton('Send question').closest('form')!)
  expect(mock.mock.calls.filter(([url]) => String(url).endsWith('/conversation'))).toHaveLength(0)
  await act(async () => finishOpening(Response.json(doc)))
  await briefCount(0)
  expect(reviewButton('Send question')).toBeEnabled()
  fireEvent.click(reviewButton('Send question'))
  const summary = (await screen.findByText(insight)).parentElement!
  expect(mock.mock.calls.find(([url]) => String(url).endsWith('/conversation'))?.[1]?.headers).toMatchObject({
    'X-Review-Session-Id': doc.review_session_id, 'X-Review-Brief-Id': doc.brief_id,
    'X-Review-Workspace': expect.any(String),
  })
  expect(within(summary).getByText('Retrieval insight')).toBeVisible()
  const headers = screen.getAllByText('Written evidence', {selector: 'summary > span'})
  expect(headers[0].parentElement).toHaveTextContent('3 sources')
  expect(headers[1].parentElement).toHaveTextContent('1 source')
  const coverage = screen.getByText('About sources and coverage')
  const warning = screen.getByText(/Some requested information is incomplete/)
  const execution = screen.getByText(/Execution details/)
  const questions = screen.getByRole('heading', {name: 'Questions to explore'})
  for (const [before, after] of [[questions, coverage], [coverage, warning], [warning, execution]]) {
    expect(before.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  }
  expect(reviewButton(addButton)).toBeVisible()
  expect(screen.getByText('“An ineligible excerpt.”')).not.toBeVisible()
  fireEvent.click(headers[0])
  fireEvent.click(headers[1])
  const writtenBlock = headers[0].closest('details')!
  const repeated = headers[1].closest('details')!
  expect(within(writtenBlock).getAllByRole('button', {name: 'Add to Brief'})).toHaveLength(2)
  expect(writes).toHaveLength(0)
  fireEvent.click(within(summary).getByRole('button', {name: 'Add to Brief'}))
  await briefCount(1)
  const ineligible = within(writtenBlock).getByRole('button', {name: /^Source 3:/})
  fireEvent.click(ineligible)
  const preview = within(screen.getByRole('region', {name: 'Selected source'}))
  expect(preview.queryByRole('button', {name: 'Add to Brief'})).toBeNull()
  fireEvent.click(preview.getByRole('button', {name: 'Close source'}))
  const excerptLink = within(writtenBlock).getByRole('button', {name: /^Source 1:/})
  fireEvent.click(excerptLink)
  const inspect = within(screen.getByRole('region', {name: 'Selected source'}))
  fireEvent.click(inspect.getByRole('button', {name: 'Add to Brief'}))
  await briefCount(2)
  expect(inspect.getByRole('button', {name: 'Undo'})).toBeEnabled()
  fireEvent.click(inspect.getByRole('button', {name: 'Close source'}))
  expect(excerptLink).toHaveFocus()
  expect(within(writtenBlock).getByRole('button', {name: 'Undo'})).toBeVisible()
  expect(within(repeated).getByRole('button', {name: 'Undo'})).toBeVisible()
  expect(writes.map(w => JSON.parse(String(w.body)))).toEqual([
    {turn_id: 'turn', candidate_id: 'one'}, {turn_id: 'turn', candidate_id: 'passage-0'},
  ])
  fireEvent.click(reviewButton('Open review brief'))
  const evidence = await screen.findByRole('region', {name: 'Evidence from Gallup Again'})
  expect(within(evidence).getAllByRole('blockquote').map(quote => quote.textContent)).toEqual([
    insight, 'First exact\nline break on 06-30-2026.',
  ])
  expect(doc.evidence[1].original_text).toBe(excerpts[0])
  expect(within(evidence).getByRole('button', {name: 'Manager Note · 06-30-2026'})).toBeVisible()
  expect(evidence).not.toHaveTextContent(/manager_notes|observation_text|bounded keyword search|T00:00:00/)
  fireEvent.click(reviewButton('Return to Review Assistant'))
  await briefCount(2)
  expect(within((await screen.findByText(insight)).parentElement!).getByRole('button', {name: 'Undo'})).toBeVisible()
  const replayed = screen.getAllByText('Written evidence', {selector: 'summary > span'})[1]
  if (!replayed.closest('details')!.open) fireEvent.click(replayed)
  fireEvent.click(within(replayed.closest('details')!).getByRole('button', {name: 'Undo'}))
  await briefCount(1)
  expect(doc.evidence.map(entry => entry.display_text)).toEqual([insight])
})

describe('review brief workspace', () => {
  it('opens the employee subtab directly before and after starting a brief', async () => {
    setup()
    const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
    mock.mockImplementation(async (url, options) =>
      [briefRoot, briefPath].includes(String(url)) ? Response.json(documentFixture()) : original(url, options))
    await screen.findByRole('option', {name: /Manager persona/})
    fireEvent.change(screen.getByLabelText('Sign in or switch demo persona'), {target: {value: '60'}})
    fireEvent.click(await screen.findByRole('button', {name: /Report 7/}))

    const tab = await screen.findByRole('button', {name: 'Review Brief'})
    fireEvent.click(tab)
    expect(tab).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('heading', {name: 'Report 7'})).toBeVisible()
    expect(screen.getByText('Open the Review Assistant to start a brief for this employee.')).toBeVisible()
    expect(mock.mock.calls.some(([url]) => String(url).includes('/review-sessions'))).toBe(false)

    fireEvent.click(reviewButton('Open Review Assistant'))
    await screen.findByRole('button', {name: 'Open review brief'})
    fireEvent.click(reviewButton('Close chat'))
    fireEvent.click(tab)
    expect(await screen.findByText('Stored overview display text.')).toBeVisible()
    expect(reviewButton('Edit brief')).toBeVisible()

    fireEvent.click(reviewButton('Show direct reports'))
    fireEvent.click(screen.getByRole('button', {name: /Report 8/}))
    await screen.findByRole('heading', {name: 'Report 8'})
    expect(reviewButton('Overview')).toHaveAttribute('aria-current', 'page')
    fireEvent.click(reviewButton('Review Brief'))
    expect(screen.getByText('Open the Review Assistant to start a brief for this employee.')).toBeVisible()
    expect(screen.queryByText('Stored overview display text.')).toBeNull()
    expect(mock.mock.calls.filter(([url]) => String(url).includes('/review-sessions')).map(([url]) => url)).toEqual([briefRoot, briefPath])
  })

  it.each([false, true])('renders the exact read and preserves the launcher tab from Records=%s', async records => {
    setup()
    const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
    const doc = documentFixture()
    if (records) {
      doc.state = 'approved'
      doc.approved_at = doc.updated_at
      doc.sections[0].blocks = ['First saved paragraph.', 'Second saved paragraph.'].map(display_text =>
        ({block_id: display_text, origin: 'manager', type: 'paragraph', display_text}))
      doc.evidence = [entryFixture({}), groupEntryFixture(),
      entryFixture({entry_id: 'entry-3', candidate_id: 'three', type: 'proposed_action',
        display_text: 'Discuss support options.', intended_section: null, sources: [],
        claim_scope: {level: 'suggestion', employee_id: null, group_id: null, group_name: null, group_type: null,
          survey_id: null, wave: null, coverage_notes: null, period: '2026'}})]
    }
    mock.mockImplementation(async (url, options) =>
      [briefRoot, briefPath].includes(String(url)) ? Response.json(doc) : original(url, options))
    await openForReview(records)
    const location = window.location.href
    fireEvent.click(await screen.findByRole('button', {name: 'Open review brief'}))
    const article = await screen.findByRole('article', {name: 'Brief document'})
    expect(screen.queryByRole('dialog')).toBeNull()
    const employeeView = screen.getByRole('navigation', {name: 'Employee view'})
    expect(within(employeeView).getAllByRole('button').map(button => button.textContent)).toEqual(['Overview', 'Records & Documents', 'Review Brief'])
    expect(within(employeeView).getByRole('button', {name: 'Review Brief'})).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('heading', {name: 'Report 7'})).toBeVisible()
    expect(screen.getByText(new RegExp(records ? 'Dec.*Approved' : 'Dec.*Draft'))).toHaveTextContent('Report 7')
    expect(within(article).getByText('Stored overview display text.')).toBeVisible()
    expect(within(article).getByText('Original overview text.')).not.toBeVisible()
    const outline = screen.getByRole('navigation', {name: 'Document outline'})
    const links = within(outline).getAllByRole('link')
    expect(links.map(link => link.textContent)).toEqual(['Employee Overview', ...managerSections.map(([, title]) => title), 'Evidence from Gallup Again'])
    for (const link of links) {
      link.focus()
      // jsdom does not synthesize the link's click from Enter.
      fireEvent.click(link, {detail: 0})
      expect(within(article).getByRole('heading', {name: link.textContent!})).toHaveFocus()
    }
    expect(window.location.href).toBe(location)
    const evidence = within(article).getByRole('region', {name: 'Evidence from Gallup Again'})
    expect(evidence.querySelector('svg')).toBeInTheDocument()
    if (records) {
      expect(screen.queryByRole('button', {name: 'Edit brief'})).toBeNull()
      const strengths = within(article).getByRole('region', {name: 'Strengths & Accomplishments'})
      expect([...strengths.querySelectorAll('.preserve-lines')].map(p => p.textContent)).toEqual(['First saved paragraph.', 'Second saved paragraph.'])
      expect(within(evidence).getAllByRole('blockquote').map(quote => quote.textContent)).toEqual(doc.evidence.map(entry => entry.display_text))
      expect(within(strengths).queryByText('Current task finding.')).toBeNull()
      for (const original of within(evidence).getAllByText('Original task finding.')) expect(original).not.toBeVisible()
      expect(evidence).not.toHaveTextContent(/Three assigned tasks|14 responses/)
      const refs = within(evidence).getAllByRole('list', {name: 'Source references'})
      expect(within(refs[0]).getByRole('button', {name: 'Task 4 · September 2026'})).toBeVisible()
      expect(within(refs[1]).getByRole('button', {name: 'Team survey'})).toBeVisible()
      expect(within(evidence).getByText(groupContext)).toBeVisible()
      expect(within(evidence).getByText('Proposed action (suggestion)')).toBeVisible()
      expect(within(evidence).getAllByText(/Intended section/)).toHaveLength(2)
      expect(within(evidence).getByText('No source records attached.')).toBeVisible()
    } else {
      expect(within(article).getAllByText(/Manager assessment/)).toHaveLength(5)
      expect(within(evidence).getByText('No evidence collected.')).toBeVisible()
    }
    const requests = mock.mock.calls.filter(([url]) => [briefPath, briefRoot].includes(String(url)))
    const workspace = (requests[0][1]?.headers as Record<string,string>)['X-Review-Workspace']
    expect(requests[1]).toMatchObject([briefPath, {method: 'GET', headers: {'X-Review-Workspace': workspace, 'X-Demo-Employee-Id': '60'}}])
    fireEvent.click(reviewButton('Return to Review Assistant'))
    await screen.findByRole('button', {name: 'Open review brief'})
    expect(reviewButton(records ? 'Records & Documents' : 'Overview')).toHaveAttribute('aria-current', 'page')
    expect(mock.mock.calls.filter(([url]) => [briefPath, briefRoot].includes(String(url))).map(([, req]) => req?.method)).toEqual(['POST', 'GET'])
    expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage) + window.location.href).not.toMatch(/b2026|s2026|Stored overview/)
    expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage) + window.location.href).not.toContain(workspace)
  })

  it('resumes chat from the loaded brief during a read outage and reopens after undo', async () => {
    setup()
    const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
    const doc = documentFixture()
    let chats = 0, mutations = 0
    let failReads = false
    mock.mockImplementation(async (url, options) => {
      const path = String(url)
      if (path.endsWith('/conversation')) { chats++; return Response.json(reply('turn')) }
      if (path.startsWith(briefPath + '/evidence')) {
        mutations++
        doc.evidence = options?.method === 'DELETE' ? [] : [entryFixture({})]
        return Response.json(doc)
      }
      if (path === briefPath && failReads) return Response.json({}, {status: 503})
      if ([briefRoot, briefPath].includes(path)) return Response.json(doc)
      return original(url, options)
    })
    await openForReview()
    await briefCount(0)
    askInDrawer()
    fireEvent.click((await screen.findAllByRole('button', {name: addButton}))[0])
    await briefCount(1)
    fireEvent.click(reviewButton('Open review brief'))
    await screen.findByText('Current task finding.')
    failReads = true
    fireEvent.click(reviewButton('Return to Review Assistant'))
    await briefCount(1)
    expect(screen.getByText('Session answers (1)')).toBeVisible()
    expect(doc.evidence).toHaveLength(1)
    fireEvent.click(reviewButton('Undo'))
    await briefCount(0)
    failReads = false
    fireEvent.click(reviewButton('Open review brief'))
    await screen.findByText('No evidence collected.')
    expect(screen.queryByText('Current task finding.')).toBeNull()
    expect([chats, mutations, doc.evidence.length]).toEqual([1, 2, 0])
  })

  it.each([403, 404])('retries with the same target and renders unavailable status %s without replacing the brief', async status => {
    setup()
    const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
    const reads: RequestInit[] = []
    const doc = documentFixture()
    mock.mockImplementation(async (url, options) => {
      if (String(url) === briefRoot) return Response.json(doc)
      if (String(url) === briefPath) {
        reads.push(options!)
        return Response.json({}, {status: reads.length === 1 ? 503 : status})
      }
      return original(url, options)
    })
    await openForReview()
    fireEvent.click(await screen.findByRole('button', {name: 'Open review brief'}))
    expect(screen.getByText('Loading review brief…')).toBeVisible()
    fireEvent.click(await screen.findByRole('button', {name: 'Retry read'}))
    await screen.findByText(status === 403 ? 'Brief access unavailable.' : /The saved brief is unavailable/)
    expect(screen.queryByRole('article', {name: 'Brief document'})).toBeNull()
    expect(reads[1].headers).toEqual(reads[0].headers)
    expect(reads[1].method).toBe('GET')
    fireEvent.click(reviewButton('Return to Review Assistant'))
    if (status === 404) await screen.findByRole('button', {name: 'Start new brief'})
    else await screen.findByText('Brief access unavailable.')
    expect(mock.mock.calls.filter(([url]) => String(url) === briefRoot)).toHaveLength(1)
  })

  it.each(['tab', 'view', 'persona'])('discards a late document when changing %s', async scope => {
    setup()
    const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
    const doc = documentFixture()
    let finish!: (response: Response) => void
    let signal: AbortSignal | null | undefined
    mock.mockImplementation(async (url, options) => {
      if (String(url) === briefRoot) return Response.json(doc)
      if (String(url) === briefPath) {
        signal = options?.signal
        return new Promise(resolve => { finish = resolve })
      }
      return original(url, options)
    })
    await openForReview()
    fireEvent.click(await screen.findByRole('button', {name: 'Open review brief'}))
    expect(screen.getByText('Loading review brief…')).toBeVisible()
    if (scope === 'tab') fireEvent.click(reviewButton('Overview'))
    else if (scope === 'view') fireEvent.click(reviewButton('Team Overview'))
    else fireEvent.change(screen.getByLabelText('Sign in or switch demo persona'), {target: {value: '69'}})
    await act(async () => { finish(Response.json(doc)) })
    expect(signal?.aborted).toBe(true)
    if (scope === 'view') fireEvent.click(reviewButton('Employees'))
    expect(screen.queryByText('Stored overview display text.')).toBeNull()
    expect(screen.queryByRole('heading', {name: 'Performance Review Brief'})).toBeNull()
  })
})

function editableBrief(initial = documentFixture()) {
  setup()
  const mock = vi.mocked(fetch), original = mock.getMockImplementation()!
  const operations: {path: string; method: string; workspace: string}[] = []
  const inspections: object[] = []
  let doc = initial, nextBlock = 0
  let intercept: ((path: string, apply: () => Response) => Promise<Response> | Response) | undefined
  let inspect: ((body: object) => Promise<Response> | Response) | undefined
  mock.mockImplementation(async (url, options) => {
    const path = String(url), request = options!
    if (path === briefRoot || (path === briefPath && request.method === 'GET')) return Response.json(doc)
    if (path.endsWith('/conversation')) return Response.json(reply('turn'))
    const body = request.body ? JSON.parse(String(request.body)) : {}
    if (path === briefPath + '/source-inspections') {
      inspections.push(body)
      return inspect?.(body) ?? Response.json({}, {status: 404})
    }
    if (!path.startsWith(briefPath + '/')) return original(url, options)
    const suffix = path.slice(briefPath.length)
    const headers = request.headers as Record<string, string>
    operations.push({path: suffix, method: request.method!, workspace: headers['X-Review-Workspace']})
    const apply = () => {
      expect(new Headers(headers).has('If-Match')).toBe(false)
      if (suffix.startsWith('/download/')) {
        if (doc.state !== 'approved') return Response.json({}, {status: 409})
        const format = suffix.split('/').at(-1)
        return new Response('fixture file bytes', {headers: {
          'Content-Type': format === 'pdf' ? 'application/pdf' :
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          'Content-Disposition': format === 'pdf'
            ? `attachment; filename="chloe-sren-2026-review-brief.pdf"; filename*=UTF-8''chlo%C3%A9-s%C3%B8ren-2026-review-brief.pdf`
            : 'attachment; filename="test-person-2026-review-brief.docx"',
        }})
      }
      const next = structuredClone(doc)
      if (suffix === '/approval' || suffix === '/reopen') {
        const approving = suffix === '/approval'
        next.state = approving ? 'approved' : 'draft'
        next.approved_at = approving ? next.updated_at : null
      }
      if (suffix === '/overview') next.overview.display_text = body.display_text
      if (suffix.startsWith('/sections/')) {
        const section = next.sections.find(item => item.key === suffix.split('/')[2])!
        section.blocks = body.blocks.map((block: {block_id?: string}) =>
          ({...block, origin: 'manager', block_id: block.block_id ?? 'saved-' + ++nextBlock}))
      }
      if (suffix === '/evidence-order') {
        expect([...body.entry_ids].sort()).toEqual(next.evidence.map(entry => entry.entry_id).sort())
        next.evidence = body.entry_ids.map((id: string) => next.evidence.find(item => item.entry_id === id)!)
      }
      if (suffix.startsWith('/evidence/')) {
        const id = suffix.split('/').at(-1)
        if (request.method === 'DELETE') next.evidence = next.evidence.filter(item => item.entry_id !== id)
        else next.evidence.find(item => item.entry_id === id)!.display_text = body.display_text
      }
      if (suffix === '/evidence' && request.method === 'POST') {
        next.evidence.push(entryFixture({...body, entry_id: 'recollected', display_text: 'Observation one'}))
      }
      doc = next
      return Response.json(doc)
    }
    return intercept?.(suffix, apply) ?? apply()
  })
  return {
    mock, operations, inspections, current: () => doc, replace: (next: ReviewBrief) => { doc = next },
    intercept: (handler?: typeof intercept) => { intercept = handler },
    inspect: (handler?: typeof inspect) => { inspect = handler },
  }
}

async function openEditor() {
  fireEvent.click(await screen.findByRole('button', {name: 'Open review brief'}))
  const edit = await screen.findByRole('button', {name: 'Edit brief'})
  expect(edit).toBeVisible()
  fireEvent.click(edit)
}

describe('review brief editing', () => {
  it('saves pending edits before approving and downloads the approved brief in both formats', async () => {
    const entry = groupEntryFixture()
    const server = editableBrief({...documentFixture(), evidence: [entry]})
    server.inspect(() => Response.json({source: entry.sources[0], detail: {group_name: 'Branch Operations'}}))
    const downloads: string[] = []
    const createObjectURL = vi.fn(() => 'blob:brief-fixture')
    vi.stubGlobal('URL', Object.assign(class extends URL {}, {createObjectURL, revokeObjectURL: vi.fn()}))
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push(this.download)
    })
    try {
      await openForReview()
      await openEditor()
      expect(screen.getByText(groupContext)).toBeVisible()
      expect(reviewButton('Download PDF')).toBeDisabled()
      expect(reviewButton('Download Word')).toBeDisabled()
      fireEvent.change(screen.getByLabelText('Overview display text'), {target: {value: 'Saved before approval.'}})
      fireEvent.click(reviewButton('Approve brief'))
      expect(await screen.findByText(/Dec.*Approved$/)).toBeVisible()
      expect(screen.queryByText(/Revision/)).toBeNull()
      expect(server.current().overview.display_text).toBe('Saved before approval.')
      expect(screen.queryByLabelText('Overview display text')).toBeNull()
      expect(screen.getByText(groupContext)).toBeVisible()
      fireEvent.click(screen.getByText('Original AI text'))
      expect(screen.getByText(entry.original_text)).toBeVisible()
      fireEvent.click(screen.getByRole('button', {name: 'Team survey'}))
      const source = screen.getByRole('region', {name: 'Selected source'})
      expect(await within(source).findByText('Branch Operations')).toBeVisible()
      fireEvent.click(within(source).getByRole('button', {name: 'Close source'}))
      fireEvent.click(reviewButton('Download PDF'))
      await waitFor(() => expect(downloads).toEqual(['chloé-søren-2026-review-brief.pdf']))
      fireEvent.click(reviewButton('Download Word'))
      await waitFor(() => expect(downloads).toEqual(['chloé-søren-2026-review-brief.pdf', 'test-person-2026-review-brief.docx']))
      expect(server.current().state).toBe('approved')
      fireEvent.click(reviewButton('Reopen for editing'))
      await waitFor(() => expect(reviewButton('Download PDF')).toBeDisabled())
      expect(await screen.findByRole('button', {name: 'Approve brief'})).toBeEnabled()
      expect(server.current().approved_at).toBeNull()
      expect(server.current().evidence).toEqual([entry])
      expect(screen.getByText(groupContext)).toBeVisible()
      expect(screen.getByText('Saved before approval.')).toBeVisible()
      fireEvent.click(reviewButton('Edit brief'))
      fireEvent.change(screen.getByLabelText('Overview display text'), {target: {value: 'Saved before reapproval.'}})
      fireEvent.click(reviewButton('Approve brief'))
      expect(await screen.findByText('Saved before reapproval.')).toBeVisible()
      expect(reviewButton('Download Word')).toBeEnabled()
      expect(server.operations.map(({path, method}) => [path, method])).toEqual([
        ['/overview', 'PATCH'], ['/approval', 'POST'], ['/download/pdf', 'GET'],
        ['/download/docx', 'GET'], ['/reopen', 'POST'],
        ['/overview', 'PATCH'], ['/approval', 'POST'],
      ])
      expect(new Set(server.operations.map(operation => operation.workspace)).size).toBe(1)
    } finally {
      clicked.mockRestore()
    }
  })

  it.each([503, 200])('requires recovery and explicit approval after an unconfirmed save (%s)', async status => {
    const server = editableBrief()
    server.intercept(() => Response.json(server.current(), {status}))
    await openForReview()
    await openEditor()
    const overview = screen.getByLabelText('Overview display text')
    fireEvent.change(overview, {target: {value: 'Unconfirmed until retried.'}})
    fireEvent.click(reviewButton('Approve brief'))
    const retry = await screen.findByRole('button', {name: 'Retry save'})
    expect(overview).toHaveValue('Unconfirmed until retried.')
    expect(reviewButton('Approve brief')).toBeDisabled()
    expect(reviewButton('Download PDF')).toBeDisabled()
    expect(server.operations.map(operation => operation.path)).toEqual(['/overview'])
    server.intercept()
    fireEvent.click(retry)
    await screen.findByText('Saved', {exact: true})
    expect(server.current().state).toBe('draft')
    fireEvent.click(reviewButton('Approve brief'))
    expect(await screen.findByText(/Dec.*Approved$/)).toBeVisible()
    expect(server.operations.map(operation => operation.path)).toEqual(['/overview', '/overview', '/approval'])
  })

  it('refreshes the brief when a download finds it reopened', async () => {
    const initial = {...documentFixture(), state: 'approved' as const, approved_at: '2026-12-06T00:00:00Z'}
    const server = editableBrief(initial)
    await openForReview()
    fireEvent.click(await screen.findByRole('button', {name: 'Open review brief'}))
    const download = await screen.findByRole('button', {name: 'Download PDF'})
    server.replace({...initial, state: 'draft', approved_at: null})
    fireEvent.click(download)
    expect(await screen.findByRole('button', {name: 'Approve brief'})).toBeEnabled()
    expect(download).toBeDisabled()
    expect(server.operations.map(({path}) => path)).toEqual(['/download/pdf'])
  })

  it('authors all five sections and saves ordered server-assigned block IDs through reopening', async () => {
    const server = editableBrief()
    await openForReview()
    await openEditor()
    for (const [, title] of managerSections) {
      const section = within(screen.getByRole('region', {name: title}))
      fireEvent.click(section.getByRole('button', {name: `Add paragraph to ${title}`}))
      const input = section.getByRole('textbox', {name: 'Paragraph 1'})
      expect(input).toHaveFocus()
      fireEvent.change(input, {target: {value: title + ' draft'}})
    }
    const title = managerSections[0][1]
    const section = within(screen.getByRole('region', {name: title}))
    fireEvent.click(section.getByRole('button', {name: `Add heading to ${title}`}))
    fireEvent.change(section.getByRole('textbox', {name: 'Heading 2'}), {target: {value: 'Highlights'}})
    fireEvent.click(section.getByRole('button', {name: 'Move Heading 2 up'}))
    for (const text of ['First bullet', 'Second bullet', 'Removed bullet']) {
      fireEvent.click(section.getByRole('button', {name: `Add bullet item to ${title}`}))
      fireEvent.change(document.activeElement!, {target: {value: text}})
    }
    fireEvent.click(section.getByRole('button', {name: 'Remove Bullet item 5'}))
    fireEvent.click(reviewButton('Return to Review Assistant'))
    await briefCount(0)
    const confirmed = server.current()
    expect(confirmed.sections.map(item => item.blocks.find(block => block.type === 'paragraph')?.display_text))
      .toEqual(managerSections.map(([, name]) => name + ' draft'))
    expect(confirmed.sections[0].blocks.map(block => block.type)).toEqual(['heading', 'paragraph', 'bullet', 'bullet'])
    expect(server.operations.every(op => op.method === 'PUT')).toBe(true)
    expect(new Set(server.operations.map(op => op.workspace)).size).toBe(1)
    const originalIds = confirmed.sections[0].blocks.map(block => block.block_id)
    await openEditor()
    fireEvent.change(screen.getByRole('textbox', {name: 'Heading 1'}), {target: {value: 'Edited heading'}})
    fireEvent.click(reviewButton('Return to Review Assistant'))
    await briefCount(0)
    expect(server.current().sections[0].blocks.map(block => block.block_id)).toEqual(originalIds)
    fireEvent.click(reviewButton('Open review brief'))
    expect(await screen.findByRole('heading', {name: 'Edited heading', level: 4})).toBeVisible()
    expect(screen.getByText('First bullet').parentElement?.tagName).toBe('UL')
    expect(screen.getByText('Second bullet').parentElement).toBe(screen.getByText('First bullet').parentElement)
  })

  it('edits frozen display text, inspects sources, and recollects removed evidence at the end', async () => {
    const initial = documentFixture()
    const locator = {field: 'observation_text', start: 0, end: 22}
    const source = {record_id: 'manager_notes:4', category: 'manager_notes', label: 'manager_notes / observation_text',
      coverage_role: 'contributing' as const, period: 'September 2026', locator}
    const metricSource = {record_id: 'employees:7', category: 'profile', label: 'Name record',
      coverage_role: 'sample' as const, period: 'Current profile', locator: null}
    initial.overview.metrics = [{key: 'display_name', definition: 'Recorded employee name.', value: 'Report 7', unit: 'name',
      as_of: '2026-12-03', coverage: {period: 'Current profile'}, scope: 7, sources: [metricSource],
      missing_reason: null, numerator: null, denominator: null, exclusions: null,
      comparator: {value: 'Earlier name', period: '2025', sources: []}}]
    initial.evidence = [entryFixture({sources: [source]}),
      entryFixture({entry_id: 'suggestion', candidate_id: 'two', type: 'discussion_question', sources: [], intended_section: 'discussion'})]
    const server = editableBrief(initial)
    server.inspect(body => 'metric_key' in body ? Response.json({source: metricSource, detail: {display_name: 'Report 7'}})
      : Response.json({source, detail: {passage: 'Original task finding.'}}))
    await openForReview()
    await briefCount(2)
    askInDrawer()
    await screen.findByText('Session answers (1)')
    await openEditor()
    fireEvent.change(screen.getByRole('textbox', {name: 'Overview display text'}), {target: {value: 'Local overview'}})
    expect(server.operations).toHaveLength(0)
    await waitFor(() => expect(server.current().overview.display_text).toBe('Local overview'))
    expect(server.current().overview.original_text).toBe(initial.overview.original_text)
    expect(server.current().overview.metrics).toEqual(initial.overview.metrics)
    fireEvent.click(screen.getByText('Original deterministic overview and frozen metrics'))
    fireEvent.click(screen.getByText(/display name · Report 7/))
    expect(screen.getByText('Recorded employee name.')).toBeVisible()
    expect(screen.getByText(/2025 · Earlier name/)).toBeVisible()
    for (const [index, name] of [/Name record/, 'Manager Note · September 2026'].entries()) {
      const before = server.current()
      const link = screen.getByRole('button', {name})
      fireEvent.click(link)
      const preview = screen.getByRole('region', {name: 'Selected source'})
      expect(preview).toHaveFocus()
      expect(await within(preview).findByText(index ? '“Original task finding.”' : 'Report 7')).toBeVisible()
      if (index) {
        expect(within(preview).getByRole('heading', {name: 'Manager Note · September 2026'})).toBeVisible()
        expect(preview).not.toHaveTextContent(/manager_notes|observation_text|contributing/)
      } else expect(preview).toHaveTextContent('Current profile · illustrative sample')
      fireEvent.click(within(preview).getByRole('button', {name: 'Close source'}))
      expect(link).toHaveFocus()
      expect(server.current()).toEqual(before)
    }
    expect(server.inspections).toEqual([{metric_key: 'display_name', record_id: 'employees:7'},
      {entry_id: 'entry-1', record_id: 'manager_notes:4', locator}])
    expect(screen.getByText('No source records attached.')).toBeVisible()
    server.inspect(() => Response.json({passage: 'Forbidden fixture text'}, {status: 404}))
    fireEvent.click(screen.getByRole('button', {name: 'Manager Note · September 2026'}))
    expect(await screen.findByText('This source is unavailable for inspection.')).toBeVisible()
    expect(screen.queryByText('Forbidden fixture text')).toBeNull()
    fireEvent.click(reviewButton('Close source'))
    fireEvent.change(screen.getByRole('textbox', {name: 'Evidence 1 display text'}), {target: {value: 'Manager wording'}})
    fireEvent.click(reviewButton('Move evidence 1 down'))
    await waitFor(() => expect(server.current().evidence.map(entry => entry.entry_id)).toEqual(['suggestion', 'entry-1']))
    expect(server.current().evidence[1]).toEqual({...initial.evidence[0], display_text: 'Manager wording'})
    fireEvent.click(reviewButton('Remove evidence 2'))
    fireEvent.click(reviewButton('Return to Review Assistant'))
    await briefCount(1)
    expect(await screen.findByText('Session answers (1)')).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: addButton}))
    await briefCount(2)
    expect(server.current().evidence.map(entry => entry.entry_id)).toEqual(['suggestion', 'recollected'])
  })

  it('reconciles a lost insertion response and preserves text typed while the insert was pending', async () => {
    const server = editableBrief()
    let loseResponse!: () => void
    server.intercept((_, apply) => {
      apply()
      server.intercept()
      return new Promise((_, reject) => { loseResponse = () => reject(new TypeError('Connection lost')) })
    })
    await openForReview()
    await openEditor()
    fireEvent.click(reviewButton('Add heading to Strengths & Accomplishments'))
    const heading = screen.getByRole('textbox', {name: 'Heading 1'})
    await waitFor(() => expect(loseResponse).toBeTypeOf('function'))
    fireEvent.change(heading, {target: {value: 'Newer typing'}})
    expect(server.operations).toHaveLength(1)
    await act(async () => { loseResponse() })
    expect(heading).toHaveFocus()
    expect(heading).toHaveValue('Newer typing')
    await waitFor(() => expect(server.current().sections[0].blocks[0]?.display_text).toBe('Newer typing'))
    expect(server.current().sections[0].blocks).toEqual([
      {block_id: 'saved-1', origin: 'manager', type: 'heading', display_text: 'Newer typing'},
    ])
    expect(server.operations).toHaveLength(2)
  })

  it('retains input when a failed save reveals a different saved edit', async () => {
    const server = editableBrief()
    await openForReview()
    await openEditor()
    const overview = screen.getByRole('textbox', {name: 'Overview display text'})
    const document = server.current()
    server.replace({...document, overview: {...document.overview, display_text: 'Another saved edit'}})
    server.intercept(() => {
      server.intercept()
      return Response.json({}, {status: 503})
    })
    fireEvent.change(overview, {target: {value: 'My unsaved edit'}})
    const unload = new Event('beforeunload', {cancelable: true})
    window.dispatchEvent(unload)
    expect(unload.defaultPrevented).toBe(true)
    expect(screen.getByText('Unsaved changes')).toBeVisible()
    expect(server.operations).toHaveLength(0)
    const reapply = await screen.findByRole('button', {name: 'Reapply reviewed changes'})
    expect(screen.getByText('Another saved edit')).toBeVisible()
    expect(overview).toHaveValue('My unsaved edit')
    expect(server.operations).toHaveLength(1)
    fireEvent.click(reapply)
    await screen.findByText('Saved', {exact: true})
    expect(server.current().overview.display_text).toBe('My unsaved edit')
    expect(server.operations).toHaveLength(2)
  })

  it('offers retry, stay, and deliberate discard when leaving is blocked', async () => {
    const server = editableBrief()
    server.intercept(() => Response.json({}, {status: 503}))
    await openForReview()
    await openEditor()
    const overview = screen.getByRole('textbox', {name: 'Overview display text'})
    fireEvent.change(overview, {target: {value: 'Pending overview'}})
    fireEvent.click(reviewButton('Return to Review Assistant'))
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.click(await screen.findByRole('button', {name: 'Stay with edits'}))
    expect(overview).toHaveValue('Pending overview')
    server.intercept()
    fireEvent.click(reviewButton('Retry save'))
    await screen.findByText('Saved', {exact: true})
    expect(server.current().overview.display_text).toBe('Pending overview')
    server.intercept(() => Response.json({}, {status: 503}))
    fireEvent.change(overview, {target: {value: 'Discard this text'}})
    fireEvent.click(reviewButton('Return to Review Assistant'))
    fireEvent.click(await screen.findByRole('button', {name: 'Leave and discard local changes'}))
    await briefCount(0)
    expect(server.mock.mock.calls.filter(([url, options]) => url === briefPath && options?.method === 'GET')).toHaveLength(4)
    await openEditor()
    expect(screen.getByRole('textbox', {name: 'Overview display text'})).toHaveValue('Pending overview')
  })

  it('ignores a late inspection after a persona switch', async () => {
    const initial = documentFixture()
    const evidence = entryFixture({})
    initial.evidence = [evidence]
    const server = editableBrief(initial)
    let complete!: (response: Response) => void
    server.inspect(() => new Promise(resolve => { complete = resolve }))
    await openForReview()
    await openEditor()
    fireEvent.click(screen.getByRole('button', {name: 'Task 4 · September 2026'}))
    fireEvent.change(screen.getByLabelText('Sign in or switch demo persona'), {target: {value: '69'}})
    await act(async () => complete(Response.json({source: evidence.sources[0], detail: {passage: 'Old scope text'}})))
    expect(screen.queryByText('Old scope text')).toBeNull()
    expect(screen.queryByRole('region', {name: 'Selected source'})).toBeNull()
    expect(server.mock.mock.calls.find(([url]) => String(url).endsWith('/source-inspections'))?.[1]?.signal?.aborted).toBe(true)
  })

  it('waits for an in-flight write before changing employee tabs', async () => {
    const server = editableBrief()
    let completeWrite!: () => void
    server.intercept((_, apply) => new Promise(resolve => { completeWrite = () => resolve(apply()) }))
    await openForReview()
    await openEditor()
    fireEvent.click(reviewButton('Add paragraph to Strengths & Accomplishments'))
    await waitFor(() => expect(completeWrite).toBeTypeOf('function'))
    const tabs = within(screen.getByRole('navigation', {name: 'Employee view'}))
    fireEvent.click(tabs.getByRole('button', {name: 'Records & Documents'}))
    expect(tabs.getByRole('button', {name: 'Review Brief'})).toHaveAttribute('aria-current', 'page')
    await act(async () => completeWrite())
    await waitFor(() => expect(tabs.getByRole('button', {name: 'Records & Documents'})).toHaveAttribute('aria-current', 'page'))
    expect(server.current().sections[0].blocks).toHaveLength(1)
    expect(screen.queryByRole('article', {name: 'Brief document'})).toBeNull()
  })

  it('revalidates the exact expired brief after a write and offers explicit replacement', async () => {
    const server = editableBrief()
    await openForReview()
    await openEditor()
    const respond = server.mock.getMockImplementation()!
    server.mock.mockImplementation(async (url, options) => url === briefPath || String(url).startsWith(briefPath + '/')
      ? Response.json({}, {status: 404}) : respond(url, options))
    fireEvent.change(screen.getByRole('textbox', {name: 'Overview display text'}), {target: {value: 'Local context'}})
    expect(await screen.findByText(/The saved brief is unavailable/)).toBeVisible()
    expect(screen.queryByRole('article', {name: 'Brief document'})).toBeNull()
    fireEvent.click(reviewButton('Return to Review Assistant'))
    expect(await screen.findByRole('button', {name: 'Start new brief'})).toBeVisible()
    expect(server.mock.mock.calls.filter(([url, options]) => url === briefPath && options?.method === 'GET')).toHaveLength(3)
    expect(server.mock.mock.calls.filter(([url]) => url === briefRoot)).toHaveLength(1)
  })
})
