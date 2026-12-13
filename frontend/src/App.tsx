import { useCallback, useLayoutEffect, useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { flushSync } from 'react-dom'
import { DemoLogin } from './DemoEntry'
import Governance from './Governance'
import type { GovernanceSection } from './Governance'
import BrandMark from './BrandMark'
import HealthStatus from './HealthStatus'
import EmployeeOverview from './EmployeeOverview'
import { createReviewWorkspace } from './reviewBrief'
import type { BriefResume, DrawerBrief } from './reviewBrief'
import ReviewBriefPage from './ReviewBriefPage'
import type { BriefExitGuard } from './ReviewBriefPage'
import { ReviewDrawerSession } from './ReviewDrawerSession'
import { getWorkRecords, WorkRecords } from './ManagerRecords'
import type { WorkRecordBundle } from './ManagerRecords'
import type { SourceNavigator } from './OrchestrationResults'
import TeamOverview from './TeamOverview'
import { theme } from '../config/theme'
import { ApiError, demoRequest } from './api/demo'
import type { Catalog, Current, Dashboard, Employee, ReportPage } from './api/demo'

const roleLabel = { manager: 'Manager', employee: 'Employee', hr_admin: 'HR/Admin' }
const defaultReviewWidthVw = 25
const chatTextScales = [1, 1.25, 1.5]
function initials(name: string) { return name.split(' ').map(x => x[0]).slice(0, 2).join('') }
function dateLabel(value: string | null) { return value ? new Date(`${value}T12:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : 'Not recorded' }
function remember(value: number | null) { try { if (value === null) localStorage.removeItem('demo.employee_id'); else localStorage.setItem('demo.employee_id', String(value)) } catch { /* Memory-only selection remains available. */ } }
function saved(): number | null { try { const value = localStorage.getItem('demo.employee_id'); return value !== null && /^-?\d+$/.test(value) ? Number(value) : null } catch { return null } }

const demoLoginManagerId = 60

function leaveBrief(guard: BriefExitGuard, action: () => void) {
  if (guard.current) guard.current(action)
  else action()
}

function EmployeesView({ active, actor, onInvalid, onOpenTeam, onReportIssue, demoLogin, exitGuard, alpha=false }: {
  active: boolean; demoLogin: boolean; actor: Current; onInvalid: () => void; onOpenTeam: () => void; onReportIssue: () => void; exitGuard: BriefExitGuard; alpha?: boolean
}) {
  const [reports, setReports] = useState<Employee[]>([])
  const [reportsOpen, setReportsOpen] = useState(true)
  const [cursor, setCursor] = useState<number | null>(null)
  const [selected, setSelected] = useState<number | null>(null)
  const [assistantPending, setAssistantPending] = useState(false)
  const [search, setSearch] = useState('')
  const [reportError, setReportError] = useState('')
  const [loadingReports, setLoadingReports] = useState(true)
  const [retry, setRetry] = useState(0)
  const [dashboard, setDashboard] = useState<Dashboard | null>(null)
  const [dashboardError, setDashboardError] = useState('')
  const [dashboardRetry, setDashboardRetry] = useState(0)
  const [tab, setTab] = useState<'overview' | 'records'>('overview')
  const [showingBrief, setShowingBrief] = useState(false)
  const [recordsEntry, setRecordsEntry] = useState<{
    initialRecordId?: string; initialCategory?: 'tasks' | 'goals'; preloadedBundle?: WorkRecordBundle
  }>({})
  const requests = useRef(new Set<AbortController>())
  const [reviewWorkspace] = useState(createReviewWorkspace)
  const [briefResume, setBriefResume] = useState<BriefResume>(null)
  const clearReviewHistory = useCallback(() => {
    const session = selected === null ? undefined : reviewWorkspace.reports.get(selected)
    if (session) session.history = []
  }, [selected, reviewWorkspace])
  const actorId = actor.persona.employee_id
  const sessionBrief = selected === null ? undefined : reviewWorkspace.reports.get(selected)?.brief
  const briefTarget = useMemo(() => selected === null || !sessionBrief ? null : {
    actorId, employeeId: selected, year: sessionBrief.year, workspace: reviewWorkspace.secret,
    ...sessionBrief.handles,
  }, [actorId, selected, sessionBrief, reviewWorkspace])
  const admin = actor.persona.role === 'hr_admin'
  function failure(error: unknown) {
    if (error instanceof ApiError && (error.status === 401 || error.code === 'invalid_demo_request')) onInvalid()
    return error instanceof Error ? error.message : 'Request failed.'
  }
  useEffect(() => () => { for (const request of requests.current) request.abort() }, [])
  useEffect(() => {
    const controller = new AbortController()
    setLoadingReports(true); setReportError(''); setReports([])
    void demoRequest<ReportPage>('/manager/reports', actorId, controller.signal).then(page => {
      if (!controller.signal.aborted) { setReports(page.reports); setCursor(page.next_after_employee_id); setLoadingReports(false) }
    }).catch(error => { if (!controller.signal.aborted) { setReportError(failure(error)); setLoadingReports(false) } })
    return () => controller.abort()
  }, [actorId, retry])
  useEffect(() => {
    setDashboard(null); setDashboardError('')
    if (selected === null) return
    const controller = new AbortController()
    void demoRequest<Dashboard>(`/manager/reports/${selected}/dashboard`, actorId, controller.signal).then(data => {
      if (!controller.signal.aborted) setDashboard(data)
    }).catch(error => { if (!controller.signal.aborted) setDashboardError(failure(error)) })
    return () => controller.abort()
  }, [actorId, selected, dashboardRetry])
  const [preparation, setPreparation] = useState<{invoker: HTMLButtonElement} | null>(null)
  useEffect(() => {
    if (!active && showingBrief) {
      setShowingBrief(false)
      setPreparation(null)
      setBriefResume('revalidate')
    }
  }, [active, showingBrief])
  const launcher = useRef<HTMLButtonElement>(null)
  const activateLauncher = useCallback(() => {
    const button = launcher.current
    if (button && !button.closest('[hidden]')) button.click()
  }, [])
  const overviewActive = !showingBrief && tab === 'overview'
  const recordsActive = !showingBrief && tab === 'records'
  const autoOpenAssistant = active && overviewActive && !preparation && assistantPending && dashboard?.employee.employee_id === selected ? activateLauncher : undefined
  const drawer = useRef<HTMLElement>(null)
  const [drawerWidth, setDrawerWidth] = useState(defaultReviewWidthVw)
  const [chatSizeIndex, setChatSizeIndex] = useState(0)
  const chatTextScale = chatTextScales[chatSizeIndex]
  const nextChatSizeIndex = (chatSizeIndex + 1) % chatTextScales.length
  const chatSizeLabel = `Chat text size ${chatTextScale * 100}%. Change to ${chatTextScales[nextChatSizeIndex] * 100}%`
  const dragStart = useRef({ x: 0, width: defaultReviewWidthVw })
  function resizeDrawer(width: number) {
    setDrawerWidth(Math.min(100, Math.max(defaultReviewWidthVw, width)))
  }
  function openPreparation(invoker: HTMLButtonElement) {
    setAssistantPending(false)
    setDrawerWidth(defaultReviewWidthVw)
    setReportsOpen(false)
    setBriefResume(briefResume === 'revalidate' ? 'revalidate' : null)
    setPreparation({invoker})
  }
  function openBrief() {
    setAssistantPending(false)
    setShowingBrief(true)
  }
  function returnToAssistant(loadedBrief: DrawerBrief | null) {
    const invoker = launcher.current
    if (!preparation && invoker) openPreparation(invoker)
    setBriefResume(loadedBrief ?? (briefTarget ? 'revalidate' : null))
    setShowingBrief(false)
  }
  useLayoutEffect(() => {
    if (!preparation || showingBrief) return
    const panel = drawer.current
    const header = document.querySelector('.app-header')
    if (!panel || !header) return
    const focusTarget = document.getElementById(`employee-${selected}-question`) ?? panel
    focusTarget.focus({preventScroll: true})
    const alignDrawer = () => {
      panel.style.top = `${Math.max(0, header.getBoundingClientRect().bottom)}px`
    }
    alignDrawer()
    window.addEventListener('resize', alignDrawer)
    window.addEventListener('scroll', alignDrawer, {passive: true})
    return () => {
      window.removeEventListener('resize', alignDrawer)
      window.removeEventListener('scroll', alignDrawer)
    }
  }, [preparation, selected, showingBrief])
  function closePreparation() {
    const invoker = preparation?.invoker
    flushSync(() => setPreparation(null))
    if (invoker?.isConnected && !invoker.closest('[hidden]')) invoker.focus({preventScroll: true})
  }
  useEffect(() => {
    if (!preparation || showingBrief) return
    function dismiss(event: KeyboardEvent) {
      if (event.key === 'Escape' && !drawer.current?.closest('[hidden]')) closePreparation()
    }
    document.addEventListener('keydown', dismiss)
    return () => document.removeEventListener('keydown', dismiss)
  }, [preparation, showingBrief])
  function openRecords(entry: typeof recordsEntry) {
    leaveBrief(exitGuard, () => {
      if (showingBrief) setBriefResume('revalidate')
      setPreparation(null)
      setRecordsEntry(entry)
      setTab('records')
      setShowingBrief(false)
    })
  }
  const sourceRequest = useRef<AbortController | null>(null)
  useLayoutEffect(() => () => sourceRequest.current?.abort(), [active, preparation, selected, showingBrief])
  const openSource: SourceNavigator = (source, button, showInChat) => {
    sourceRequest.current?.abort()
    if (source.category === 'q12_results') {
      setPreparation(null)
      onOpenTeam()
      return
    }
    const recordId = typeof source.fields.row_id === 'string' ? source.fields.row_id : source.record_id
    if (selected === null || !/^(performance_reviews|self_assessments|employee_goals|project_tasks|employee_training):-?\d+$/.test(recordId)) {
      showInChat()
      return
    }
    const controller = new AbortController()
    sourceRequest.current = controller
    const current = () => !controller.signal.aborted && button.isConnected && !button.closest('[hidden]')
    void getWorkRecords(actorId, selected, controller.signal).then(bundle => {
      if (!current()) return
      if (bundle.records.some(record => record.record_id === recordId)) {
        openRecords({initialRecordId: recordId, preloadedBundle: bundle})
      } else showInChat()
    }, () => { if (current()) showInChat() })
  }
  function selectReport(id: number) {
    leaveBrief(exitGuard, () => {
      if (selected !== id) {
        setDashboard(null)
        setPreparation(null)
        setBriefResume(null)
        setRecordsEntry({})
      } else if (showingBrief) {
        setPreparation(null)
        setBriefResume('revalidate')
      }
      setSelected(id)
      setTab('overview')
      setShowingBrief(false)
      setAssistantPending(demoLogin && (id !== selected || !preparation))
    })
  }
  async function loadMore() {
    const controller = new AbortController(); requests.current.add(controller)
    setLoadingReports(true); setReportError('')
    try {
      const page = await demoRequest<ReportPage>(`/manager/reports?after_employee_id=${cursor}`, actorId, controller.signal)
      if (!controller.signal.aborted) { setReports(old => [...old, ...page.reports]); setCursor(page.next_after_employee_id) }
    } catch (error) { if (!controller.signal.aborted) setReportError(failure(error)) }
    finally { requests.current.delete(controller); if (!controller.signal.aborted) setLoadingReports(false) }
  }
  const filtered = reports.filter(e => `${e.display_name} ${e.position_title}`.toLowerCase().includes(search.toLowerCase()))
  const toggleLabel = reportsOpen ? (admin ? 'Hide employees' : 'Hide direct reports') : (admin ? 'Show employees' : 'Show direct reports')
  return <div className={reportsOpen ? 'workspace' : 'workspace reports-collapsed'}>
    <aside className="reports-drawer">
      <button type="button" className="reports-toggle" aria-label={toggleLabel} title={toggleLabel}
        aria-expanded={reportsOpen} aria-controls="direct-reports-panel" onClick={() => setReportsOpen(open => !open)}>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none">
          <path d="m10 3-5 5 5 5" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      <div className="reports-clip" inert={!reportsOpen} aria-hidden={!reportsOpen} id="direct-reports-panel">
        <div className="team-panel">
          <div className="panel-heading">
            <div><p className="eyebrow">{admin ? 'Company-wide' : 'Your team'}</p><h2>{admin ? 'All employees' : 'Direct reports'}</h2></div>
            <span className="count">{reports.length}{cursor !== null ? '+' : ''}</span>
          </div>
          <label className="search-label"><span>{admin ? 'Find in loaded employees' : 'Find in loaded reports'}</span><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search names or roles" /></label>
          <p className="scope-caption">{admin ? 'All employees · Load more to browse all' : 'Current employees · Active & Leave'}</p>
          {reportError && <div className="error" role="alert">{reportError}<button onClick={() => { setSelected(null); setRetry(x => x+1) }}>Retry reports</button></div>}
          {loadingReports && <p role="status">Loading reports…</p>}
          {!loadingReports && !reportError && filtered.length === 0 && <p className="muted">{reports.length ? (admin ? 'No matches among loaded employees.' : 'No matching reports in this page.') : admin ? 'No employee records available.' : 'No eligible current direct reports.'}</p>}
          <div className="report-list">{filtered.map(employee => <button aria-pressed={selected === employee.employee_id} className={`report ${selected === employee.employee_id ? 'selected' : ''}`} key={employee.employee_id} onClick={() => selectReport(employee.employee_id)}>
            <span className="avatar">{initials(employee.display_name)}</span><span><strong>{employee.display_name}</strong><small>{employee.position_title}</small></span><span aria-hidden="true">›</span>
          </button>)}</div>
          {cursor !== null && <button className="secondary more" onClick={() => void loadMore()} disabled={loadingReports}>{admin ? 'Load more employees' : 'Load more reports'}</button>}
        </div>
      </div>
    </aside>
    <div className="detail-panel">
      {selected === null ? <section className="welcome"><BrandMark className="welcome-mark" /><p className="eyebrow">A thoughtful conversation starts here</p><h2>Prepare with context.</h2><p>Select an employee to explore their recorded work and prepare an evidence-grounded conversation.</p><div className="journey"><span>01 · Select a report</span><span>02 · Explore progress</span><span>03 · Prepare a conversation</span></div></section> : dashboardError ? <section className="error" role="alert">{dashboardError}<button onClick={() => setDashboardRetry(x => x+1)}>Retry overview</button></section> : !dashboard ? <section role="status" className="empty">Loading employee overview…</section> : <>
        <header className="employee-masthead">
          <div className="employee-header">
            <span className="avatar large">{initials(dashboard.employee.display_name)}</span>
            <div className="employee-identity">
              <p className="eyebrow">Employee overview</p>
              <h2>{dashboard.employee.display_name}</h2>
              <p className="muted">{dashboard.employee.position_title}</p>
            </div>
            <div className="employee-header-details">
              <span className={`tag ${dashboard.employee.employment_status === 'Active' ? 'active' : 'leave'}`}>{dashboard.employee.employment_status}</span>
              <div className="employee-meta"><span>Joined <b>{dateLabel(dashboard.hire_date)}</b></span><span>In role since <b>{dateLabel(dashboard.role_start_date)}</b></span></div>
            </div>
          </div>
        </header>
        <nav className="tabs" aria-label="Employee view">
          <button aria-current={overviewActive ? 'page' : undefined} className={overviewActive ? 'current' : ''} onClick={() => leaveBrief(exitGuard, () => {
            if (showingBrief) {
              setPreparation(null)
              setBriefResume('revalidate')
            }
            if (recordsEntry.preloadedBundle) setRecordsEntry({...recordsEntry, preloadedBundle: undefined})
            setTab('overview')
            setShowingBrief(false)
          })}>Overview</button>
          <button aria-current={recordsActive ? 'page' : undefined} className={recordsActive ? 'current' : ''}
            onClick={() => openRecords(recordsEntry)}>Records & Documents</button>
          <button aria-current={showingBrief ? 'page' : undefined} className={showingBrief ? 'current' : ''} onClick={openBrief}>Review Brief</button>
        </nav>
        <div hidden={!overviewActive}><EmployeeOverview onAutoOpenAssistant={autoOpenAssistant} key={selected} actorId={actorId} subjectId={selected} onRecord={id => openRecords({initialRecordId: id})} active={overviewActive} onOpenGoals={() => openRecords({initialCategory: 'goals'})} onOpenTasks={() => openRecords({initialCategory: 'tasks'})}/>
        </div>
          <aside ref={drawer} id="review-assistant" className="review-drawer" role="dialog" tabIndex={-1}
            aria-label={`Review assistant for ${dashboard.employee.display_name}`} hidden={!preparation || showingBrief} inert={!preparation || showingBrief}
            style={{width: `${drawerWidth}vw`, '--chat-text-scale': chatTextScale} as CSSProperties}>
            <div className="review-resize-handle" role="separator" tabIndex={0}
              aria-label="Review assistant width" aria-controls="review-assistant" aria-orientation="vertical"
              aria-valuemin={defaultReviewWidthVw} aria-valuemax={100} aria-valuenow={Math.round(drawerWidth)}
              aria-valuetext={`${Math.round(drawerWidth)}% of window width`}
              onPointerDown={event => {
                if (!event.isPrimary || event.button !== 0) return
                event.currentTarget.setPointerCapture(event.pointerId)
                dragStart.current = {x: event.clientX, width: drawerWidth}
              }}
              onPointerMove={event => {
                if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
                resizeDrawer(dragStart.current.width + (dragStart.current.x - event.clientX) * 100 / window.innerWidth)
              }}
              onKeyDown={event => {
                switch (event.key) {
                  case 'ArrowLeft': resizeDrawer(drawerWidth + 1); break
                  case 'ArrowRight': resizeDrawer(drawerWidth - 1); break
                  case 'Home': resizeDrawer(defaultReviewWidthVw); break
                  case 'End': resizeDrawer(100); break
                  default: return
                }
                event.preventDefault()
              }}/>
            <header><div><h2><span aria-hidden="true">✧</span> Review Assistant</h2>
              <p>For {dashboard.employee.display_name}</p></div>
              <div className="assistant-header-actions">
                <button type="button" className="assistant-text-size" aria-label={chatSizeLabel} title={chatSizeLabel}
                  onClick={() => setChatSizeIndex(nextChatSizeIndex)}>Aa</button>
                <button className="assistant-close" aria-label="Close chat" title="Close chat" onClick={closePreparation}>×</button>
              </div>
            </header>
            {!showingBrief && <ReviewDrawerSession workspace={reviewWorkspace} onOpenBrief={openBrief} onOpenSource={openSource} onReportIssue={onReportIssue} resume={briefResume} open={!!preparation} key={selected} actorId={actorId} subjectId={selected} firstName={dashboard.employee.display_name.split(' ')[0]} alpha={alpha}/>}
          </aside>
        <button ref={launcher} className="chat-launcher" hidden={!!preparation || showingBrief} aria-haspopup="dialog" aria-controls="review-assistant"
          onClick={e => openPreparation(e.currentTarget)}>
          Ask about {dashboard.employee.display_name.split(' ')[0]} <span aria-hidden="true">✦</span>
        </button>
        {tab === 'records' && <div className="tab-content" hidden={showingBrief}>
          <WorkRecords key={selected} actorId={actorId} subjectId={selected} {...recordsEntry}/>
        </div>}
        {showingBrief && active && <div className="tab-content"><ReviewBriefPage
          key={briefTarget ? JSON.stringify([briefTarget.actorId, briefTarget.employeeId, briefTarget.review_session_id, briefTarget.brief_id]) : selected}
          target={briefTarget} exitGuard={exitGuard} onDenied={clearReviewHistory} onReturn={returnToAssistant}/></div>}
      </>}
    </div>
  </div>
}

function Workspace({ actor, onInvalid, demoLogin, exitGuard, alpha=false }: {
  demoLogin: boolean; actor: Current; onInvalid: () => void; exitGuard: BriefExitGuard; alpha?: boolean
}) {
  const [view, setView] = useState<'employees' | 'team' | 'company' | 'governance'>('employees')
  const [teamVisited, setTeamVisited] = useState(false)
  const [governanceSection, setGovernanceSection] = useState<GovernanceSection>('Model Performance')
  const teamTab = useRef<HTMLButtonElement>(null)
  const governanceTab = useRef<HTMLButtonElement>(null)
  const employee = actor.persona.role === 'employee'
  function openTeam() {
    leaveBrief(exitGuard, () => {
      setTeamVisited(true)
      setView('team')
      teamTab.current?.focus()
    })
  }
  function openGovernance(section: GovernanceSection) {
    if (view === 'governance') return
    leaveBrief(exitGuard, () => {
      setGovernanceSection(section)
      setView('governance')
      governanceTab.current?.focus()
    })
  }
  return <>
    <nav className="primary-nav" aria-label="Dashboard">
      <button aria-current={view === 'employees' ? 'page' : undefined} onClick={() => setView('employees')}>{employee ? 'Your Overview' : 'Employees'}</button>
      {!employee && <button ref={teamTab} aria-current={view === 'team' ? 'page' : undefined} onClick={openTeam}>Team Overview</button>}
      {actor.persona.role === 'hr_admin' && <button aria-current={view === 'company' ? 'page' : undefined} onClick={() => leaveBrief(exitGuard, () => setView('company'))}>Company Overview</button>}
      <button ref={governanceTab} className="governance-nav" aria-current={view === 'governance' ? 'page' : undefined} onClick={() => openGovernance('Model Performance')}><svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M8 1.5 13 3.5v3.8c0 3-2 5.5-5 7.2-3-1.7-5-4.2-5-7.2V3.5L8 1.5Z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round"/><path d="m5.8 7.8 1.5 1.5 3-3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>AI Governance</button>
    </nav>
    {/* Keep visited views mounted to preserve filters, drafts and loaded data. */}
    <div hidden={view !== 'employees'}>{employee ? <section className="welcome"><p className="eyebrow">{roleLabel[actor.persona.role]} persona</p><h2>Your demo identity is selected.</h2><p>Employee transparency is a work in progress. Select the Manager persona to explore review preparation.</p><p>{actor.employee.position_title} · {actor.employee.department_name ?? 'Department not recorded'}</p></section> : <EmployeesView active={view === 'employees'} demoLogin={demoLogin} actor={actor} onInvalid={onInvalid} onOpenTeam={openTeam} onReportIssue={() => openGovernance('Appeals & Feedback')} exitGuard={exitGuard} alpha={alpha}/>}</div>
    {teamVisited && <div hidden={view !== 'team'}><TeamOverview actorId={actor.persona.employee_id}/></div>}
    {view === 'company' && <section className="welcome"><h2>Company Overview</h2><p>Company-wide summaries are a work in progress.</p></section>}
    {view === 'governance' && <Governance admin={actor.persona.role === 'hr_admin'} initialSection={governanceSection}/>}
  </>
}

export default function App() {
  const demoLogin = import.meta.env.VITE_ENABLE_DEMO_LOGIN !== 'false'
  const [signedIn, setSignedIn] = useState(false)
  if (demoLogin && !signedIn) return <DemoLogin onSignIn={() => setSignedIn(true)}/>
  return <DemoWorkspace demoLogin={demoLogin} onSignOut={() => setSignedIn(false)}/>
}

function DemoWorkspace({demoLogin, onSignOut}: {demoLogin: boolean; onSignOut: () => void}) {
  const exitGuard = useRef<BriefExitGuard['current']>(null)
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [candidate, setCandidate] = useState<number | null>(() => demoLogin ? demoLoginManagerId : saved())
  const [current, setCurrent] = useState<Current | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [resolving, setResolving] = useState(false)
  function clear() { setCandidate(null); setCurrent(null); setResolving(false); remember(null) }
  useEffect(() => {
    const controller = new AbortController(); setCatalog(null); setError(''); setCurrent(null)
    void demoRequest<Catalog>('/demo/personas', null, controller.signal).then(value => {
      if (controller.signal.aborted) return
      setCatalog(value)
      setCandidate(old => { if (old !== null && !value.personas.some(p => p.employee_id === old)) { remember(null); return null }; return old })
    }).catch(reason => { if (!controller.signal.aborted) setError(reason.message) })
    return () => controller.abort()
  }, [attempt])
  useEffect(() => {
    setCurrent(null)
    if (candidate === null || catalog === null) return
    const controller = new AbortController(); setResolving(true); setError('')
    void demoRequest<Current>('/demo/me', candidate, controller.signal).then(value => {
      if (!controller.signal.aborted) { setCurrent(value); setResolving(false); remember(value.persona.employee_id) }
    }).catch(reason => {
      if (!controller.signal.aborted) { setError(reason.message); setResolving(false); if (reason instanceof ApiError && (reason.status === 401 || reason.status === 422)) clear() }
    })
    return () => controller.abort()
  }, [candidate, catalog])
  const team = current && current.persona.role !== 'employee' ? current.employee : null
  return <div className="app-shell" style={{'--review-width': `${defaultReviewWidthVw}vw`} as CSSProperties}><header className="app-header"><a className="brand" href="#" onClick={e => { e.preventDefault(); leaveBrief(exitGuard, () => { clear(); if (demoLogin) onSignOut() }) }}><BrandMark /><span>{theme.brand.name}<span className="brand-sub">{theme.brand.descriptor}</span></span></a><span className="environment">SYNTHETIC DATA DEMO</span><HealthStatus /></header>
    <div id="demo-identity-notice" className="demo-banner"><strong>Demo identity</strong> — anyone can select these synthetic personas; this is not authentication.</div>
    <main className="app-main">
      <section className="team-context" aria-labelledby="team-context-heading">
        <div>
          {team && <p className="eyebrow">{theme.brand.companyName}</p>}
          <h1 id="team-context-heading">{team ? team.team_name ?? 'Team not recorded' : theme.brand.companyName}</h1>
        </div>
        {team && <dl><dt>Department</dt><dd>{team.department_name ?? 'Department not recorded'}</dd></dl>}
        <div className="persona-picker">
          <span className="persona-avatar" aria-hidden="true">
            {current ? initials(current.persona.display_name) : (
              <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.6" focusable="false">
                <circle cx="10" cy="6.5" r="3"/>
                <path d="M3.5 17a6.5 6.5 0 0 1 13 0" strokeLinecap="round"/>
              </svg>
            )}
          </span>
          {current && <span className="persona-caption" aria-hidden="true">
            <strong>{current.persona.display_name}</strong>
            <small>{roleLabel[current.persona.role]}</small>
            <span className="persona-sign-out">Sign out</span>
          </span>}
          <select id="persona" aria-label="Sign in or switch demo persona" aria-describedby="demo-identity-notice"
            className={candidate === null ? 'signed-out' : undefined} value={candidate ?? ''} disabled={!catalog?.personas.length}
            onChange={e => {
              const next = Number(e.target.value)
              leaveBrief(exitGuard, () => { setCurrent(null); setCandidate(next); remember(null) })
            }}>
            <option value="" disabled>Sign in</option>
            {catalog?.personas.map(p => <option key={p.employee_id} value={p.employee_id}>{p.display_name} · {roleLabel[p.role]}</option>)}
          </select>
        </div>
      </section>
      {error && <div className="error" role="alert">{error}<button onClick={() => setAttempt(x => x+1)}>Retry connection</button></div>}{!catalog && !error && <p role="status">Loading demo personas…</p>}{resolving && candidate !== null && catalog && !current && !error && <p role="status">Resolving selected persona…</p>}{catalog && catalog.personas.length === 0 && <div className="empty">No configured Active personas are available.</div>}
      {current ? <Workspace demoLogin={demoLogin} key={current.persona.employee_id} actor={current} onInvalid={clear} exitGuard={exitGuard} alpha={catalog?.orchestration_alpha} /> : catalog && !error && !resolving && <section className="welcome"><BrandMark className="welcome-mark" /><p className="eyebrow">Evidence for better conversations</p><h2>Walk into every review prepared.</h2><p>Choose a Manager demo persona above to explore direct reports, understand recorded progress, and prepare a grounded conversation.</p><div className="journey"><span>Read-only corporate data</span><span>Scoped direct reports</span><span>Traceable evidence</span></div></section>}
    </main><footer className="app-footer"><span>{theme.brand.name} · Fall 2026 DNSC Competition</span><span>Selena Owen, Lucas Ryan, Kevin Estesham, Surafel Debebe</span></footer></div>
}
