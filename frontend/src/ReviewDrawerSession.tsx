import { useEffect, useRef, useState } from 'react'
import { ApiError, demoRequest } from './api/demo'
import { Conversation, unavailableStarters } from './ManagerRecords'
import type { StarterQuestions } from './ManagerRecords'
import type { SourceNavigator } from './OrchestrationResults'
import { collected, reviewBriefReadTimeoutMs } from './reviewBrief'
import type { BriefResume, Candidate, DrawerBrief, PeriodSession, ReviewBrief, ReviewWorkspace } from './reviewBrief'

interface Props {
  actorId: number
  subjectId: number
  alpha?: boolean
  firstName: string
  open: boolean
  workspace: ReviewWorkspace
  resume: BriefResume
  onOpenBrief: () => void
  onOpenSource: SourceNavigator
  onReportIssue: () => void
}

export function ReviewDrawerSession({actorId, subjectId, firstName, alpha, open, workspace, resume, onOpenBrief, onOpenSource, onReportIssue}: Props) {
  const [session] = useState<PeriodSession>(() => {
    const known = workspace.reports.get(subjectId)
    if (known) return known
    const created: PeriodSession = {history: []}
    workspace.reports.set(subjectId, created)
    return created
  })
  const [brief, setBrief] = useState<DrawerBrief | null>(null)
  const [status, setStatus] = useState<'loading'|'ready'|'lost'|'denied'|'failed'>('loading')
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [starters, setStarters] = useState<StarterQuestions>()
  const active = useRef<AbortController | null>(null)
  const locked = useRef(false)
  const root = `/manager/reports/${subjectId}/review-sessions`
  const secret = workspace.secret
  const readOnReturn = resume !== null
  function failure(error: unknown) {
    const code = error instanceof ApiError ? error.status : 0
    setBrief(null)
    if ([401,403,404,410].includes(code)) {
      active.current?.abort()
      setPending(false)
      setStarters(unavailableStarters)
    }
    if ([404,410].includes(code) && session.brief) setStatus('lost')
    else if ([401,403,404,410].includes(code)) {
      if (readOnReturn) session.history = []
      setStatus('denied')
    }
    else setStatus('failed')
    setNotice('')
  }
  function read(path: string, signal: AbortSignal, method: 'GET'|'POST'|'DELETE', body?: object) {
    return demoRequest<ReviewBrief>(path, actorId, signal, undefined, undefined, undefined, {
      method, body, headers: {'X-Review-Workspace': secret},
      timeoutMs: method === 'GET' || path === root ? reviewBriefReadTimeoutMs : undefined,
    })
  }
  useEffect(() => {
    setBrief(null)
    setStarters(undefined)
    setPending(false)
    locked.current = false
    setNotice('')
    if (!open) return
    const controller = new AbortController()
    active.current = controller
    void demoRequest<{questions: StarterQuestions}>(
      `/manager/reports/${subjectId}/insights/conversation-starters`, actorId, controller.signal
    ).then(result => {
      if (!controller.signal.aborted) setStarters(result.questions)
    }).catch(() => {
      if (!controller.signal.aborted) setStarters(unavailableStarters)
    })
    const handles = session.brief?.handles
    // The document view already read and verified this brief for the current workspace.
    if (attempt === 0 && resume && resume !== 'revalidate' && resume.employee_id === subjectId &&
        resume.review_session_id === handles?.review_session_id && resume.brief_id === handles.brief_id) {
      setBrief(resume)
      setStatus('ready')
      return () => controller.abort()
    }
    setStatus('loading')
    const request = readOnReturn && handles
      ? read(`${root}/${handles.review_session_id}/briefs/${handles.brief_id}`, controller.signal, 'GET')
      : read(root, controller.signal, 'POST', handles ?? {})
    void request.then(value => {
      if (controller.signal.aborted) return
      if (handles && (value.manager_id !== actorId || value.employee_id !== subjectId ||
          value.review_session_id !== handles.review_session_id || value.brief_id !== handles.brief_id ||
          value.period.year !== session.brief?.year)) {
        failure(new ApiError(403, 'unavailable', 'Brief access unavailable.'))
        return
      }
      session.brief = {
        handles: {review_session_id: value.review_session_id, brief_id: value.brief_id},
        year: value.period.year,
      }
      setBrief(value)
      setStatus('ready')
    }).catch(error => { if (!controller.signal.aborted) failure(error) })
    return () => controller.abort()
  }, [open, attempt, session, root, secret, actorId, subjectId, resume, readOnReturn])

  async function toggle(item: Candidate) {
    const signal = active.current?.signal
    if (!brief || brief.state !== 'draft' || !signal || signal.aborted || locked.current) return
    const path = `${root}/${brief.review_session_id}/briefs/${brief.brief_id}`
    const entry = collected(brief, item)
    locked.current = true
    setPending(true)
    setNotice('')
    try {
      const updated = entry
        ? await read(`${path}/evidence/${entry.entry_id}`, signal, 'DELETE')
        : await read(path + '/evidence', signal, 'POST', {turn_id: item.turn_id, candidate_id: item.candidate_id})
      if (!signal.aborted) setBrief(updated)
    } catch (error) {
      if (signal.aborted) return
      if (error instanceof ApiError && [401,403].includes(error.status)) { failure(error); return }
      const unavailable = error instanceof ApiError && error.status === 404
      if (unavailable) setBrief(null)
      // A lost response may already have committed. Read the exact document before offering another action.
      try {
        const current = await read(path, signal, 'GET')
        if (signal.aborted) return
        setBrief(current)
        if (unavailable && !entry && !collected(current, item)) {
          session.unavailableCandidates ??= new WeakSet()
          session.unavailableCandidates.add(item)
          setNotice('This item is no longer available to collect.')
        } else if (current.state === 'draft' && Boolean(collected(current, item)) === Boolean(entry)) {
          setNotice('The change was not confirmed. The brief has been refreshed.')
        }
      } catch (refreshError) { if (!signal.aborted) failure(refreshError) }
    } finally {
      if (!signal.aborted) { locked.current = false; setPending(false) }
    }
  }

  const headers = brief?.state === 'draft' ? {
    'X-Review-Workspace': secret, 'X-Review-Session-Id': brief.review_session_id, 'X-Review-Brief-Id': brief.brief_id,
  } : undefined
  return <>
    <section className="brief-summary" aria-label="Review brief">
      <strong>{brief ? `Reviewing Jan 1 through Dec 31, ${brief.period.year}` : 'Review period unavailable'}</strong>
      <small>Stored in memory. Reloading, inactivity or a server restart can end this workspace.</small>
      {status === 'loading' && <span role="status">Opening brief…</span>}
      {status === 'denied' && <span role="alert">Brief access unavailable.</span>}
      {status === 'lost' && <div role="alert">The saved brief is unavailable. <button onClick={() => {
        delete session.brief
        setAttempt(n => n + 1)
      }}>Start new brief</button></div>}
      {status === 'failed' && <div role="alert">Could not load the brief. <button onClick={() => setAttempt(n => n + 1)}>Retry brief</button></div>}
      {notice && <span role="status">{notice}</span>}
      <div className="brief-summary-actions">
        {brief && <button disabled={pending} onClick={onOpenBrief}>Open review brief</button>}
        <span role="status">Saved evidence · {brief?.evidence.length ?? 'Count unavailable'}{pending && ' · Updating…'}{brief?.state === 'approved' && ' · Approved'}</span>
      </div>
    </section>
    {(!open || !readOnReturn || status === 'ready') && <Conversation actorId={actorId} subjectId={subjectId} firstName={firstName} alpha={alpha} compact transcript={session}
      onOpenSource={onOpenSource}
      onReportIssue={onReportIssue}
      starterQuestions={starters}
      waitingForBrief={status === 'loading' || (status === 'ready' && !brief)}
      collection={brief ? {brief, headers, pending, toggle, unavailableCandidates: session.unavailableCandidates} : undefined}
      onAccessLoss={() => {
        active.current?.abort()
        setStarters(unavailableStarters)
        setPending(false)
        setNotice('')
        setBrief(null)
        setStatus('denied')
      }}/>}
  </>
}
