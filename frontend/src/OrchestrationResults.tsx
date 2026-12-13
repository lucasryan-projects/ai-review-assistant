import {Fragment, useEffect, useId, useRef, useState} from 'react'
import type {ReactNode} from 'react'
import type {AnswerComponent, AnswerSection, GuidanceProvenance, OrchestrationResult, Q12Record, SourceRecord} from './orchestration'
import {dateText, deltaText, keywordSearchNotice, numberText, passageLabel, percentText, readableNotice, resultTitle, sourceLabel, unique} from './orchestration'
export type {OrchestrationResult} from './orchestration'

function Notices({items}: {items: string[]}) {
  const messages = unique(items.map(readableNotice))
  return messages.length ? <ul className="answer-notices">{messages.map(t => <li key={t}>{t}</li>)}</ul> : null
}
const isKeywordNotice = (text: string) => readableNotice(text).trim() === keywordSearchNotice
const isQ12 = (kind: string) => kind === 'q12_records' || kind === 'q12_change'
const isRecordedQ12 = (result: OrchestrationResult) => result.operation !== 'discover' && isQ12(result.payload.kind)
type SourceAction = (ids: string[]) => ReactNode
type PassageAction = (resultId: string, recordId: string) => ReactNode
export type SourceNavigator = (source: SourceRecord, button: HTMLButtonElement, showInChat: () => void) => void

export function QuotedPassage({text}: {text: string}) {
  return <blockquote className="preserve-lines">{'“'}{text}{'”'}</blockquote>
}
function Table({caption, headers, children}: {caption: string; headers: string[]; children: ReactNode}) {
  return <div className="answer-table" role="region" aria-label={caption} tabIndex={0}><table>
    <caption>{caption}</caption><thead><tr>{headers.map(h => <th scope="col" key={h}>{h}</th>)}</tr></thead><tbody>{children}</tbody>
  </table></div>
}
function SurveyLabel({row}: {row: Q12Record}) {
  return <>{row.reporting_period}<small>{dateText(row.start_date)} – {dateText(row.end_date)}</small></>
}
function SurveyCaveats({rows}: {rows: Q12Record[]}) {
  return <>{rows.map(r => <p className="muted" key={`${r.reference.survey_id}:${r.reference.group_id}:${r.reference.question_id}`}>
    {r.reporting_period} · {r.reference.question_id}: {r.response_count == null ? 'Item response count not recorded' : `${r.response_count} item responses`}; {r.respondent_count} survey respondents / {r.eligible_employees} eligible.
    {r.is_suppressed && <strong> Stored suppression flag: Yes.</strong>}
  </p>)}</>
}
function ResultBody({result: r, sourceAction, passageAction}: {result: OrchestrationResult; sourceAction: SourceAction; passageAction?: PassageAction}) {
  const p = r.payload
  if (p.kind === 'records' || p.kind === 'passages') {
    if (r.outcome !== 'success' && !p.records.length) return <p>This lookup could not be completed. Whether matching records exist is unknown.</p>
    if (!p.records.length) return <p>No matching evidence was returned. This does not establish that relevant records do not exist.</p>
    if (p.kind === 'passages') return <div className="answer-excerpts">{p.records.map(row => <section key={row.record_id}>
      <p className="muted">{passageLabel(row)}</p>
      {typeof row.fields.snippet === 'string' ? <QuotedPassage text={row.fields.snippet}/> : <p>Passage text not available</p>}
      {row.fields.field_truncated === true && <p className="muted">Only a prefix of the original field was searched.</p>}
      <div className="answer-item-footer">{sourceAction([row.record_id])}{passageAction?.(r.result_id, row.record_id)}</div>
    </section>)}</div>
    if (p.records.length === 1) {
      const row = p.records[0]
      return <p>{row.title} · {row.status ?? 'Status not recorded'} · Completion date: {dateText(row.date)} {sourceAction([row.record_id])}</p>
    }
    return <Table caption="Returned task records" headers={['Task', 'Recorded status', 'Completion date', 'Source']}>
      {p.records.map(row => <tr key={row.record_id}><th scope="row">{row.title}</th><td>{row.status ?? 'Not recorded'}</td><td>{dateText(row.date)}</td><td>{sourceAction([row.record_id])}</td></tr>)}
    </Table>
  }
  if (p.kind === 'employee_metric') {
    const m = p.result.metric
    if (!m) return <p>The completion metric is unavailable. This does not mean zero completion.</p>
    return <>
      <p className="answer-metric">{percentText(m.completion_pct)} <span>{m.completed} completed / {m.denominator} eligible · All time</span></p>
      {m.denominator === 0 && <p>No eligible denominator is available for a completion percentage.</p>}
      {(m.excluded > 0 || m.unknown > 0) && <p>{m.excluded} excluded status records; {m.unknown} unknown status records. These are outside the eligible denominator.</p>}
      <p className="muted">{m.definition}</p>
      {p.result.sample_truncated && <p className="muted">Source rows are illustrative samples; the metric uses the full authorized population.</p>}
    </>
  }
  if (p.kind === 'review_comparison') {
    const m = p.result.review
    if (!m) return <p>The recorded-rating comparison is unavailable.</p>
    return <>
      <p className="muted">{p.result.window === 'all_time' ? 'All recorded review periods' : `Recorded period: ${p.result.window?.replace(/^exact_label:/, '') ?? 'Not recorded'}`} · Rating points</p>
      <Table caption="Recorded review comparison" headers={['Measure', 'Recorded value']}>
        <tr><th scope="row">Selected employee mean</th><td>{numberText(m.subject_mean)}</td></tr>
        <tr><th scope="row">Authorized teammate mean</th><td>{numberText(m.peer_mean)}</td></tr>
        <tr><th scope="row">Employee minus teammate mean</th><td>{deltaText(m.delta_rating_points, 'rating points')}</td></tr>
      </Table>
      <p>{m.subject_valid} rated employee reviews; {m.contributing_peers} contributing / {m.eligible_peers} eligible authorized teammates. Each contributing teammate has equal weight.</p>
      {(m.subject_mean == null || m.peer_mean == null) && <p>A recorded mean is missing; the comparison is unavailable.</p>}
      {(p.result.subject_sample_truncated || p.result.peer_sample_truncated) && <p className="muted">Displayed rating sources are samples of the full calculation.</p>}
    </>
  }
  if (p.kind === 'q12_records' || p.kind === 'q12_change') {
    const c = p.result.change
    if (p.kind === 'q12_change' && c) {
      return <>
        <p>{c.earlier.group_type}: {c.earlier.group_name} · {c.earlier.reference.question_id} · {c.earlier.question_text}</p>
        <Table caption="Recorded survey comparison" headers={['Measure', 'Earlier survey', 'Later survey', 'Change']}>
          <tr><th scope="row">Survey interval</th><td><SurveyLabel row={c.earlier}/></td><td><SurveyLabel row={c.later}/></td><td>Later minus earlier</td></tr>
          <tr><th scope="row">Mean rating</th><td>{numberText(c.earlier.mean_score)}</td><td>{numberText(c.later.mean_score)}</td><td>{deltaText(c.mean_delta_rating_points, 'rating points')}</td></tr>
          <tr><th scope="row">Top-box</th><td>{percentText(c.earlier.top_box_pct)}</td><td>{percentText(c.later.top_box_pct)}</td><td>{deltaText(c.top_box_delta_percentage_points, 'percentage points')}</td></tr>
        </Table><SurveyCaveats rows={[c.earlier, c.later]}/>
      </>
    }
    if (!p.result.q12.length) return <p>No accessible survey records were returned for this selection.</p>
    const discovery = r.operation === 'discover'
    return <>
      {r.selection.operation === 'compare' && <p>The requested survey change is unavailable. Only returned recorded results are shown.</p>}
      {discovery && <p>Available selections only; no survey change was calculated by discovery.</p>}
      <Table caption={discovery ? 'Available survey selections' : 'Recorded group survey results'} headers={discovery ? ['Group / item', 'Survey interval'] : ['Group / item', 'Survey interval', 'Mean rating', 'Top-box']}>
        {p.result.q12.map(row => <tr key={`${row.reference.survey_id}:${row.reference.group_id}:${row.reference.question_id}`}>
          <th scope="row">{row.group_type}: {row.group_name}<small>{row.reference.question_id} · {row.question_text}</small></th><td><SurveyLabel row={row}/></td>
          {!discovery && <><td>{numberText(row.mean_score)}</td><td>{percentText(row.top_box_pct)}</td></>}
        </tr>)}
      </Table><SurveyCaveats rows={p.result.q12}/>
      {p.result.results_truncated && <p>Only part of the available survey selection was returned.</p>}
    </>
  }
}
function resultNotices(r: OrchestrationResult): string[] {
  const p = r.payload
  if (p.kind === 'employee_metric') return [...r.gaps, ...(p.result.metric?.gaps ?? [])]
  if (p.kind === 'review_comparison') return [...r.gaps, ...(p.result.review?.gaps ?? [])]
  if (p.kind === 'q12_records' || p.kind === 'q12_change') return [...r.gaps, ...p.result.q12.flatMap(row => row.gaps), ...(p.result.change?.gaps ?? [])]
  return r.gaps
}
function ResultDisclosure({title, count, children}: {title: string; count: number; children: ReactNode}) {
  return <details className="answer-result">
    <summary className="answer-result-heading"><span>{title}</span> <small className="muted">{count} {count === 1 ? 'source' : 'sources'}</small><span className="answer-chevron" aria-hidden="true"/></summary>
    <div className="answer-result-body">{children}</div>
  </details>
}
function ResultPanel({result, sourceAction, passageAction, countSources}: {
  result: OrchestrationResult; sourceAction: SourceAction; passageAction?: PassageAction; countSources: (ids: string[]) => number
}) {
  const p = result.payload
  const ids = 'records' in p ? p.records.map(row => row.record_id) : result.source_ids
  return <ResultDisclosure title={resultTitle(result)} count={countSources(ids)}>
    <ResultBody result={result} sourceAction={sourceAction} passageAction={passageAction}/>
    <Notices items={resultNotices(result).filter(g => !isKeywordNotice(g))}/>
    {!('records' in p) && sourceAction(ids)}
    <details><summary>Definition and provenance · {resultTitle(result)}</summary>
      {'result' in p && <p>{p.result.definition_id ?? 'No definition returned'}</p>}
      {p.kind === 'passages' && <p>{keywordSearchNotice}</p>}
      <p>This result reference identifies an artifact of this request, not a database row. Sample rows do not represent the full calculation population.</p>
      <pre>{JSON.stringify({...result, gaps: result.gaps.filter(g => !isKeywordNotice(g))}, null, 2)}</pre>
    </details>
  </ResultDisclosure>
}
function CompletionComparison({results, sourceAction}: {results: OrchestrationResult[]; sourceAction: (ids: string[]) => ReactNode}) {
  return <Table caption="All-time status completion" headers={['Metric', 'Completion', 'Completed / eligible', 'Coverage and sources']}>
    {results.map(r => {
      if (r.payload.kind !== 'employee_metric' || !r.payload.result.metric) return null
      const m = r.payload.result.metric
      return <tr key={r.result_id}><th scope="row">{resultTitle(r)}</th><td>{percentText(m.completion_pct)}</td><td>{m.completed} / {m.denominator}</td><td>
        {m.denominator === 0 && <p>No eligible denominator is available.</p>}
        {(m.excluded > 0 || m.unknown > 0) && <p>{m.excluded} excluded; {m.unknown} unknown status records, outside the denominator.</p>}
        <p>{m.definition}</p><Notices items={resultNotices(r)}/>
        {r.payload.result.sample_truncated && <p>Source rows are illustrative samples; this metric uses the full authorized population.</p>}
        {sourceAction(r.source_ids)}<details><summary>Definition and provenance · {resultTitle(r)}</summary><p>The result reference is a request artifact, not a source row.</p><pre>{JSON.stringify(r, null, 2)}</pre></details>
      </td></tr>
    })}
  </Table>
}
const standingGap = (text: string) => text.startsWith('References validate membership') || text.startsWith('No sampled source rows returned;')

export function OrchestrationResults({results, components, sections, sources = [], answerText = '', gaps = [], interpretation,
  q12Context, openingIndex, openingAction, passageAction, sourceCollectionAction, onOpenSource, children}: {
  results: OrchestrationResult[]; components?: AnswerComponent[]; sections?: AnswerSection[]
  sources?: SourceRecord[]; answerText?: string; gaps?: string[]
  interpretation?: GuidanceProvenance | null
  q12Context?: boolean; openingIndex?: number; openingAction?: ReactNode; passageAction?: PassageAction; children?: ReactNode
  sourceCollectionAction?: (source: SourceRecord) => ReactNode
  onOpenSource?: SourceNavigator
}) {
  const [selected, setSelected] = useState<string | null>(null)
  const sourcePanel = useRef<HTMLElement>(null)
  const lastSourceButton = useRef<HTMLButtonElement | null>(null)
  const panelId = useId()
  const selectedSource = sources.find(s => s.record_id === selected)
  useEffect(() => { if (selected) sourcePanel.current?.focus() }, [selected])
  const sourceAction = (ids: string[]) => <span className="answer-source-links">{unique(ids).map(id => {
    const index = sources.findIndex(s => s.record_id === id)
    if (index < 0) return null
    const source = sources[index]
    return <button type="button" className="text-button" aria-controls={onOpenSource ? undefined : panelId} key={id} aria-label={`Source ${index + 1}: ${sourceLabel(source)}`} onClick={e => {
      const button = e.currentTarget
      const showInChat = () => {
        lastSourceButton.current = button
        setSelected(id)
        if (selected === id) sourcePanel.current?.focus()
      }
      if (onOpenSource) onOpenSource(source, button, showInChat)
      else showInChat()
    }}>Source {index + 1}</button>
  })}</span>
  const countSources = (ids: string[]) => unique(ids).filter(id => sources.some(source => source.record_id === id)).length
  const parts = components?.length ? components : (sections ?? []).map(s => ({kind: 'mixed' as const, text: s.text, result_ids: s.result_ids ?? [], source_ids: s.citations}))
  const shown = new Set<string>()
  const findings = parts.map(part => {
    const linked = unique(part.result_ids).flatMap(id => {
      const r = results.find(r => r.result_id === id)
      if (!r || shown.has(id) || (r.operation === 'discover' && part.kind !== 'limitation')) return []
      shown.add(id); return [r]
    })
    return {part, linked}
  })
  // Failed independent parts stay visible even if the model omitted their component.
  const failed = results.filter(r => !shown.has(r.result_id) && r.outcome !== 'success')
  failed.forEach(r => shown.add(r.result_id))
  const supporting = results.filter(r => !shown.has(r.result_id))
  const remaining = [...failed, ...supporting]
  // Give the reply one heading, with discovery as a fallback when recorded context is absent.
  const q12Finding = q12Context ? findings.find(({part, linked}) => isQ12(part.kind) || linked.some(isRecordedQ12)) : undefined
  const q12Prose = q12Finding && isQ12(q12Finding.part.kind) ? q12Finding : undefined
  const q12Panel = q12Context && !q12Prose
    ? q12Finding?.linked.find(isRecordedQ12) ?? remaining.find(isRecordedQ12) ??
      [...findings.flatMap(({linked}) => linked), ...remaining].find(r => isQ12(r.payload.kind))
    : undefined
  const q12Heading = <h4>Q12 context</h4>

  function panels(linked: OrchestrationResult[]) {
    const metrics = linked.filter(r => r.payload.kind === 'employee_metric' && r.payload.result.metric)
    const grouped = metrics.length > 1
    return linked.map(r => {
      if (grouped && metrics.includes(r)) return r === metrics[0]
        ? <ResultDisclosure key={r.result_id} title="All-time status completion" count={countSources(metrics.flatMap(m => m.source_ids))}>
          <CompletionComparison results={metrics} sourceAction={sourceAction}/>
        </ResultDisclosure> : null
      return <Fragment key={r.result_id}>
        {r === q12Panel && q12Heading}
        <ResultPanel result={r} sourceAction={sourceAction} passageAction={passageAction} countSources={countSources}/>
      </Fragment>
    })
  }
  const blocks = findings.map((finding, i) => {
    const {part, linked} = finding
    const limitation = part.kind === 'limitation'
    const opening = i === openingIndex && openingAction
    return <section className="answer-finding" aria-label={limitation ? 'Data limitation' : undefined} key={i}>
      {finding === q12Prose && q12Heading}
      {!isKeywordNotice(part.text) && <p className="preserve-lines">{part.text}</p>}
      {(opening || part.source_ids.length > 0) && <div className="answer-item-footer">
        {opening && <small className="muted">Retrieval insight</small>}
        {sourceAction(part.source_ids)}{opening}
      </div>}
      {panels(linked)}
    </section>
  })
  const perResultGaps = new Set(results.flatMap(resultNotices))
  const limitationTexts = new Set(parts.filter(p => p.kind === 'limitation').map(p => p.text))
  const remainingGaps = gaps.filter(g => !standingGap(g) && !perResultGaps.has(g) && !limitationTexts.has(g) && !isKeywordNotice(g))
  return <section aria-label="Answer findings and coverage">
    {parts.length ? blocks : <p className="preserve-lines">{answerText}</p>}
    {panels(failed)}
    <Notices items={remainingGaps}/>
    {panels(supporting)}
    {children}
    {selectedSource && <section className="answer-source-panel" tabIndex={-1} ref={sourcePanel} id={panelId} aria-label="Selected source">
      <h4>{sourceLabel(selectedSource)}</h4>
      {typeof selectedSource.fields.snippet === 'string' && <QuotedPassage text={selectedSource.fields.snippet}/>}
      <details><summary>Original source reference and recorded fields</summary><code>{selectedSource.record_id}</code><pre>{JSON.stringify(selectedSource, null, 2)}</pre></details>
      <div className="answer-item-footer">
        <button type="button" className="secondary" onClick={() => {setSelected(null); lastSourceButton.current?.focus()}}>Close source</button>
        {sourceCollectionAction?.(selectedSource)}
      </div>
    </section>}
    <details><summary>About sources and coverage</summary>
      <p>References are checked against the records and calculated results returned for this request. This does not verify every statement in the answer. Each question starts fresh.</p>
      <p>Calculated results can be valid without sampled source rows. Missing samples do not establish that relevant records do not exist.</p>
      {interpretation && interpretation.status !== 'omitted' && <p className="muted" aria-label="Interpretation guidance">
        Q12 guidance {interpretation.knowledge_version} · {interpretation.status}.
        {['available', 'partial'].includes(interpretation.status) && ' Supplied to synthesis as interpretation guidance; recorded evidence is cited separately.'}
      </p>}
      {sources.length > 0 && sourceAction(sources.map(s => s.record_id))}
      <details><summary>Original coverage notes</summary><pre>{JSON.stringify(gaps.filter(g => !isKeywordNotice(g)), null, 2)}</pre></details>
    </details>
  </section>
}
