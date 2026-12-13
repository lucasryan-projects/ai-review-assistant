import { collected } from './reviewBrief'
import type { Candidate, Collection, Transcript } from './reviewBrief'
import { useEffect, useId, useRef, useState } from 'react'
import { ApiError, demoRequest, STARTER } from './api/demo'
import type { Employee } from './api/demo'
import { OrchestrationResults } from './OrchestrationResults'
import type { SourceNavigator } from './OrchestrationResults'
import { EmployeeDocuments } from './EmployeeDocumentViewer'
import type { AnswerComponent, OrchestrationResult } from './orchestration'

export interface RecordItem { record_id: string; category: string; title: string; status: string | null; date: string | null; fields: Record<string, string | number | boolean | null> }
export interface WorkRecordBundle { employee: Employee; records: RecordItem[]; counts: Record<string, number>; gaps: string[] }
export function getWorkRecords(actorId: number, subjectId: number, signal: AbortSignal) {
  return demoRequest<WorkRecordBundle>(`/manager/reports/${subjectId}/record`, actorId, signal)
}
interface EvidenceAnchors {
  opening: {component_index: number; candidate_id: string} | null
  passages: {result_id: string; record_id: string; candidate_id: string}[]
}
export interface AIAnswer { boundBriefId?: string; q12Context?: boolean; turn_id?: string | null; candidates?: Candidate[]; evidence_anchors?: EvidenceAnchors | null; assistant_generation?: "beta"; orchestrator_version?: "v2"; interpretation?: import("./orchestration").GuidanceProvenance | null; outcome?: 'supported' | 'unsupported'; partial?:boolean; results?:OrchestrationResult[]; components?:AnswerComponent[]; mode: 'openai' | 'alpha'; sections?: {text:string;citations:string[];result_ids?:string[]}[]; execution?: {tool:string;operation?:string;outcome:string;evidence_count:number;duration_ms:number;coverage:string}[]; model_calls?:number; controller_turns?:number; content: { answer: string; discussion_questions: string[]; data_gaps: string[]; cited_record_ids: string[] }; sources: RecordItem[] }
const label = (s: string) => s.replaceAll('_', ' ').replace(/^./, x => x.toUpperCase())
const value = (v: unknown) => v == null ? 'Not recorded' : typeof v === 'boolean' ? v ? 'Yes' : 'No' : String(v)

function recordValue(record: RecordItem, key: string, v: unknown) {
  if (v != null) return typeof v === 'number' && key.endsWith('_pct') ? `${v}%` : value(v)
  if (['complete_date', 'completion_date'].includes(key) && record.status !== 'Complete' && record.status !== 'Completed') return 'Not completed'
  if (key === 'certification_expiry' && record.fields.certification_awarded === false) return 'No certification awarded'
  return value(v)
}

export function Records({ records }: { records: RecordItem[] }) {
  return <div className="record-list">{!records.length && <p className="muted">No records are available in this category.</p>}{records.map(r => <details className="source" key={r.record_id}><summary><strong>{r.title}</strong> {r.status && <span className="tag">{r.status}</span>}<small> · {r.date?.slice(0,10) ?? 'Date not recorded'}</small></summary><dl className="record-fields">{Object.entries(r.fields).map(([k,v]) => <div key={k}><dt>{label(k)}</dt><dd>{recordValue(r,k,v)}</dd></div>)}</dl><code>{r.record_id}</code></details>)}</div>
}

export const ALPHA_STARTERS = [
  'Summarize all-time goal status and training completion using the recorded counts and denominators.',
  'Compare all-time communication review ratings with authorized teammates, and find performance-review passages mentioning communication. Use no review-period filter.',
  'Discover the accessible company-wide Q01 survey records, then compare the two recorded non-overlapping survey intervals for that Company group. Report mean and top-box changes without official interpretation.',
  'Show the most recently created task records and summarize their recorded statuses.',
  'Show recorded suspended tasks.',
  'Find review or self-assessment passages mentioning communication.',
  'Show recorded suspended tasks and find review or self-assessment passages mentioning communication. Summarize the two evidence sets separately.',
]
function CollectAction({item, collection, inline = false}: {item: Candidate; collection: Collection; inline?: boolean}) {
  const entry = collected(collection.brief, item)
  return <span className={inline ? 'answer-collection' : undefined}>
    {entry && <small>Collected in Evidence from Gallup Again</small>}
    {collection.brief.state === 'draft' && <button type="button" className="secondary" disabled={collection.pending}
      onClick={() => collection.toggle(item)}>{entry ? 'Undo' : inline ? 'Add to Brief' : 'Add to Review Brief'}</button>}
  </span>
}

function CandidateList({items, collection}: {items: Candidate[]; collection: Collection}) {
  return items.map(item => {
    const scope = item.claim_scope
    return <section className="brief-candidate" key={item.candidate_id}>
      <strong>{label(item.type)}{scope.level === 'suggestion' && ' · Suggestion'}</strong>
      <p>{item.original_text}</p>
      <small>{[scope.period.replaceAll('_', ' '), scope.group_name && [scope.group_type, scope.group_name].filter(Boolean).join(' · '), scope.wave && `Wave ${scope.wave}`, scope.coverage_notes].filter(Boolean).join(' · ')}</small>
      {item.intended_section && <small>Suggested section · {label(item.intended_section)}</small>}
      {item.sources.length > 0 && <ul>{item.sources.map((source, i) => <li key={i}>{[source.label, source.record_id, source.locator && `${source.locator.field} [${source.locator.start}, ${source.locator.end})`, source.period, source.coverage_role].filter(Boolean).join(' · ')}</li>)}</ul>}
      <CollectAction item={item} collection={collection}/>
    </section>
  })
}

function ConversationReply({answer, collection, onOpenSource}: {answer: AIAnswer; collection?: Collection; onOpenSource?: SourceNavigator}) {
  const available = collection && answer.boundBriefId === collection.brief.brief_id ? collection : undefined
  const items = available ? (answer.candidates ?? []).filter(item =>
    item.turn_id === answer.turn_id && !available.unavailableCandidates?.has(item)) : []
  const anchors = answer.mode === 'alpha' ? answer.evidence_anchors : null
  const opening = anchors?.opening
  const paragraphs = answer.components ?? []
  const inlineItems = new Set<string>()
  const actions = new Map<string, Candidate>()
  for (const item of items) {
    if (available?.brief.state === 'draft' || (available && collected(available.brief, item))) {
      actions.set(item.candidate_id, item)
    }
  }
  const openingItem = opening && actions.get(opening.candidate_id)
  const openingIndex = openingItem && opening && paragraphs[opening.component_index]?.text === openingItem.original_text
    ? opening.component_index : undefined
  if (openingIndex !== undefined && openingItem) inlineItems.add(openingItem.candidate_id)
  const passageItems = new Map<string, Candidate>()
  const sourceItems = new Map<string, Candidate>()
  for (const anchor of anchors?.passages ?? []) {
    const item = actions.get(anchor.candidate_id)
    const result = answer.results?.find(r => r.result_id === anchor.result_id)
    if (item && result?.payload.kind === 'passages' && result.payload.records.some(row =>
      row.record_id === anchor.record_id && row.fields.snippet === item.original_text)) {
      passageItems.set(JSON.stringify([anchor.result_id, anchor.record_id]), item)
      sourceItems.set(anchor.record_id, item)
      inlineItems.add(item.candidate_id)
    }
  }
  const questions = answer.content.discussion_questions.length > 0 && <>
    <h4 className="answer-questions-heading">Questions to explore</h4><ul>{answer.content.discussion_questions.map((s,i)=><li key={i}>{s}</li>)}</ul>
  </>
  const candidates = available && <CandidateList collection={available} items={items.filter(item => !inlineItems.has(item.candidate_id))}/>
  return <div className="answer">
    {answer.outcome === 'unsupported' && <span className="tag">Unable to answer this question fully</span>}
    {answer.mode === 'alpha' ? <OrchestrationResults interpretation={answer.interpretation} results={answer.results ?? []}
      components={answer.components} sections={answer.sections} sources={answer.sources} answerText={answer.content.answer}
      onOpenSource={onOpenSource}
      gaps={answer.content.data_gaps} q12Context={answer.q12Context} openingIndex={openingIndex}
      openingAction={available && openingItem && <CollectAction item={openingItem} collection={available} inline/>}
      passageAction={(resultId, recordId) => {
        const item = passageItems.get(JSON.stringify([resultId, recordId]))
        return available && item && <CollectAction item={item} collection={available} inline/>
      }}
      sourceCollectionAction={source => {
        const item = sourceItems.get(source.record_id)
        return available && item && source.fields.snippet === item.original_text &&
          <CollectAction item={item} collection={available} inline/>
      }}>
      {questions}{candidates}
    </OrchestrationResults> : <>
      <p className="preserve-lines">{answer.content.answer}</p>{questions}{candidates}
      <details><summary>About sources and coverage</summary><Records records={answer.sources}/><ul>{answer.content.data_gaps.map((s,i)=><li key={i}>{s}</li>)}</ul></details>
    </>}
    {answer.partial && <p className="muted">Some requested information is incomplete. See the limitations beside each finding.</p>}
    {answer.execution && <details><summary>Execution details · {answer.execution.length} tool dispatches · {answer.model_calls} model calls · {answer.controller_turns} controller turns</summary><ul>{answer.execution.map((event,i)=><li key={i}>{event.tool}: {event.outcome} · {event.evidence_count} sources · {event.coverage} · {event.duration_ms} ms</li>)}</ul></details>}
  </div>
}

export type StarterQuestions = readonly [string | null, string | null]
export const unavailableStarters: StarterQuestions = [null, null]

export function Conversation({ actorId, subjectId, alpha=false, compact=false, firstName, transcript, collection, waitingForBrief=false, onAccessLoss, onOpenSource, onReportIssue, starterQuestions }: {
  actorId: number; subjectId: number; alpha?: boolean; compact?: boolean; firstName?: string
  transcript?: Transcript; collection?: Collection; waitingForBrief?: boolean; onAccessLoss?: (error: ApiError) => void
  onOpenSource?: SourceNavigator
  onReportIssue?: () => void
  starterQuestions?: StarterQuestions
}) {
  const [showAlphaDetails,setShowAlphaDetails]=useState(!compact)
  const alphaDetailsId=useId()
  const q12ContextDescriptionId=useId()
  const [q12Context,setQ12Context]=useState(alpha)
  const initialQuestion = compact ? '' : alpha ? ALPHA_STARTERS[0] : 'What recorded goals and development should we discuss?'
  const [draft,setDraft]=useState<{text: string; starter: string | null}>({text: initialQuestion, starter: null})
  const question = !draft.starter || starterQuestions?.includes(draft.starter) ? draft.text : ''
  const composer = useRef<HTMLTextAreaElement>(null)
  function chooseQuestion(prompt: string, prepared = false) {
    setDraft({text: prompt, starter: prepared ? prompt : null})
    composer.current?.focus({preventScroll: true})
  }
  const [answer,setAnswer]=useState<AIAnswer|null>(null)
  const [history,setHistory]=useState<{question:string;answer:AIAnswer}[]>([])
  const [busy,setBusy]=useState(false)
  const [progress,setProgress]=useState('')
  const [error,setError]=useState('')
  const request=useRef<AbortController|null>(null)
  useEffect(() => {
    request.current?.abort(); setAnswer(transcript?.history.at(-1)?.answer ?? null); setHistory(transcript?.history ?? []); setError(''); setBusy(false)
    setDraft({text: initialQuestion, starter: null})
    setQ12Context(alpha)
    return () => request.current?.abort()
  },[actorId,subjectId,alpha,initialQuestion,transcript])
  useEffect(() => {
    if (draft.starter && starterQuestions && !starterQuestions.includes(draft.starter)) {
      setDraft({text: '', starter: null})
    }
  }, [draft.starter, starterQuestions])
  async function ask() {
    if (busy || waitingForBrief || !question.trim()) return
    if (compact) setDraft({text: '', starter: null})
    const headers = collection?.headers
    const controller=new AbortController(); request.current=controller
    setBusy(true); setProgress('Request sent; waiting for the assistant…'); setError(''); setAnswer(null)
    try {
      const path=`/manager/reports/${subjectId}/conversation`
      const result=await demoRequest<AIAnswer>(path,actorId,controller.signal,question,()=>{if(!controller.signal.aborted)setProgress('Response received; reading the result…')},alpha?{q12_context:q12Context}:undefined, {headers})
      if (controller.signal.aborted) return
      const reply = {...result, q12Context: alpha && q12Context, boundBriefId: headers?.['X-Review-Brief-Id']}
      const turns = [...history, {question, answer: reply}]
      if (transcript) transcript.history = turns
      setAnswer(reply); setHistory(turns)
    } catch(e) {
      if (!controller.signal.aborted) {
        if (compact) setDraft(current => current.text ? current : draft)
        if (e instanceof ApiError && [401,403,404].includes(e.status)) onAccessLoss?.(e)
        setError(e instanceof Error ? e.message : 'Unable to prepare an answer.')
      }
    }
    finally { if (!controller.signal.aborted) setBusy(false) }
  }
  const q12Control = (alpha && <div className="q12-context-control">
      <label className="q12-context-toggle"><input type="checkbox" role="switch" checked={q12Context} disabled={busy} aria-describedby={q12ContextDescriptionId} onChange={e=>setQ12Context(e.target.checked)}/>Use Q12 context</label>
      <p className="muted" id={q12ContextDescriptionId}>{q12Context
        ? 'For your next response, seek relevant Q12 group context and guidance unless the question is clearly unrelated.'
        : 'Q12 interpretation guidance is off. Recorded survey questions can still be answered.'}</p>
    </div>)
  return <section className="conversation">
    <div className="conversation-body">
    {compact && !answer && !busy && <>
      <div className="assistant-intro">
        <h3>{firstName ? `Let’s prepare for ${firstName}’s review.` : 'Let’s prepare for the review.'}</h3>
        <p>Explore recorded performance and prepare questions for a productive conversation.</p>
      </div>
      <div className="conversation-starter-slot" aria-hidden="true"/>
    </>}
    {compact && <div className="review-prompts">
      <h4><span aria-hidden="true">✦ </span>Conversation starters</h4>
      {(starterQuestions ?? unavailableStarters).map((prompt, index) => prompt
        ? <button className="prompt-card" type="button" key={index} onClick={()=>chooseQuestion(prompt, true)}>
          <span>{prompt}</span><span aria-hidden="true">↗</span>
        </button>
        : <p className="prompt-card prompt-unavailable" key={index}>Question unavailable</p>)}
      <h4>Other ways to get started</h4>
      <div className="compact-starters">
        <button type="button" onClick={()=>chooseQuestion('What development or support needs has this employee raised in their reviews or self-assessments?')}>Locate support needs</button>
        <button type="button" onClick={()=>chooseQuestion('What is blocking her open tasks?')}>Blocked tasks</button>
      </div>
    </div>}
    {!compact && <h3>Start the Conversation</h3>}
    {alpha ? <aside className="alpha-guide" aria-label="About the Review Assistant">

      {!compact && <button type="button" aria-controls={alphaDetailsId} aria-expanded={showAlphaDetails}
        onClick={() => setShowAlphaDetails(open => !open)}>{showAlphaDetails ? 'Hide details' : 'Show details'}</button>}
      <ul id={alphaDetailsId} hidden={!showAlphaDetails}>
        <li><strong>Tasks:</strong> View recent records or filter by status and specific completion dates.</li>
        <li><strong>Written context:</strong> Find matching words in reviews, self-assessments, feedback and manager notes.</li>
        <li><strong>Coverage:</strong> Answers use limited samples for record evidence; completion and review analytics use their full authorized populations. Check the sources and coverage notes.</li>
        <li><strong>Analytics:</strong> All-time task, goal-status and training completion; recorded review comparisons with authorized teammates; recorded Q12 group results and survey comparisons.</li>
        <li><strong>Not yet supported:</strong> Continuous goal progress, relative review periods and official Q12 interpretation.</li>
        <li><strong>Each question starts fresh:</strong> Earlier answers are not used as context.</li>
      </ul>
    </aside> : !compact && <p className="muted">Answers use the selected report’s permitted work records, reviews and self-assessments. Each question is answered independently.</p>}
    {!compact && (alpha ? ALPHA_STARTERS : [STARTER]).map(starter=><button key={starter} className="starter" type="button"
      onClick={()=>setDraft({text: starter, starter: null})}>{starter} ↗</button>)}

    {!compact && q12Control}
    {busy && <p role="status">{progress}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {answer && <article><ConversationReply key={history.length} answer={answer} collection={collection} onOpenSource={onOpenSource}/></article>}
    {history.length>0 && <details><summary>Session answers ({history.length})</summary>{history.map((h,i)=><article className="source" key={i}><strong>{h.question}</strong>
      {h.answer === answer ? <><p className="preserve-lines">{h.answer.content.answer}</p><small>Sources: {h.answer.content.cited_record_ids.join(', ')}</small></> :
        <ConversationReply answer={h.answer} collection={collection} onOpenSource={onOpenSource}/>}
    </article>)}<button className="secondary" onClick={()=>{request.current?.abort();setBusy(false);if(transcript) transcript.history=[];setHistory([]);setAnswer(null)}}>Clear conversation</button></details>}
    </div>
    <form onSubmit={event => { event.preventDefault(); void ask() }}>
      <label><span className={compact ? 'assistant-sr-only' : undefined}>Your question or draft thoughts</span>
        <textarea ref={composer} id={`employee-${subjectId}-question`} value={question}
          placeholder={compact ? `Ask about ${firstName ?? 'the review'}…` : undefined}
          maxLength={alpha ? 1000 : 2000} rows={compact ? 2 : 5} onChange={event => {
            const text = event.target.value
            setDraft({text, starter: text && question ? draft.starter : null})
          }}
          onKeyDown={event => {
            if (!compact || event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
            event.preventDefault()
            event.currentTarget.form?.requestSubmit()
          }}/>
      </label>
      <div className="composer-actions">
        {compact && q12Control}
        {onReportIssue && <button className="text-button" type="button" onClick={onReportIssue}>Report an issue</button>}
        <button type="submit" disabled={busy || waitingForBrief || !question.trim()} aria-label={compact ? 'Send question' : undefined}
          title={waitingForBrief ? 'Waiting for the review brief to open' : compact ? 'Send question' : undefined}>
          {compact ? '↑' : busy ? 'Reading permitted records…' : 'Prepare with AI'}
        </button>
      </div>
    </form>
  </section>
}

export function WorkRecords({actorId,subjectId,summary=false,initialRecordId,initialCategory,preloadedBundle}: {
  actorId:number; subjectId:number; summary?:boolean; initialRecordId?:string; initialCategory?:string; preloadedBundle?:WorkRecordBundle
}) {
  const [fetchedBundle,setFetchedBundle]=useState<WorkRecordBundle|null>(null),[error,setError]=useState(''),[retry,setRetry]=useState(0)
  const bundle = preloadedBundle ?? fetchedBundle
  useEffect(() => {
    setFetchedBundle(null)
    setError('')
    if (preloadedBundle) return
    const controller = new AbortController()
    void getWorkRecords(actorId, subjectId, controller.signal)
      .then(data => { if (!controller.signal.aborted) setFetchedBundle(data) })
      .catch(error => { if (!controller.signal.aborted) setError(error.message) })
    return () => controller.abort()
  }, [actorId, subjectId, retry, preloadedBundle])
  if(error && !preloadedBundle)return <div role="alert" className="error">{error}<button onClick={()=>setRetry(x=>x+1)}>Retry records</button></div>
  if(!bundle)return <p role="status">Loading work records…</p>
  if(summary)return <section className="evidence-panel"><h3>Goals and completed training</h3><p className="muted">Goal dates are recorded plan dates, not confirmed achievement dates.</p><Records records={bundle.records.filter(r=>r.category==='goals'||(r.category==='training'&&r.status==='Completed')).slice(0,8)}/></section>
  return <section className="work-records"><p className="eyebrow">The recorded picture</p><h3>Records &amp; Documents</h3><p className="muted">Search and inspect the available employee records. Source dates reflect goal starts, task creation, training assignment and self-assessment submission. Reviews remain undated.</p>
    {Object.entries(bundle.counts).some(([category,count])=>count>bundle.records.filter(r=>r.category===category).length)&&<p role="status">This is a limited record sample (up to 200 per category). Counts and search below cover loaded records only. See coverage for full totals.</p>}
    <EmployeeDocuments key={`${actorId}:${subjectId}`} initialRecordId={initialRecordId} initialCategory={initialCategory} records={bundle.records} counts={bundle.counts} employee={bundle.employee} actorId={actorId} subjectId={subjectId}/>
    <details className="limitations"><summary>Record coverage and exclusions</summary><ul>{bundle.gaps.map(g=><li key={g}>{g}</li>)}</ul></details></section>
}
