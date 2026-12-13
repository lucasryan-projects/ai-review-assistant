import { type CSSProperties, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { demoRequest } from './api/demo'
import { Q12_SHORT } from './q12'
import TeamTakeaways from './TeamTakeaways'
import {observeOverviewSections} from './overviewMotion'
import './TeamOverview.css'

interface QItem {
  question_id: string
  text: string
  engagement_need: string | null
  mean_score: number | null
  top_box_pct: number | null
  benchmark_pct: number | null
  is_suppressed: boolean
  response_count: number | null
  score_1_count: number | null
  score_2_count: number | null
  score_3_count: number | null
  score_4_count: number | null
  score_5_count: number | null
  response_distribution?: {
    status: 'available' | 'incomplete' | 'empty' | 'inconsistent'
    percentages: number[] | null
  } | null
  company_comparison?: CompanyComparison | null
}
export interface Engagement {
  groups: {group_id: number; group_name: string; group_type: string}[]
  surveys: {survey_id: number; reporting_period: string; respondent_count?: number | null}[]
  results: {
    group_id: number; survey_id: number; items: QItem[]; category_aggregates?: CategoryAggregate[]
    engagement_mean?: number | null; scored_item_count?: number
    previous_survey_id?: number | null; previous_mean_delta?: number | null; company_mean_delta?: number | null
    strongest: string[]; opportunities: string[]; fours: string[]
  }[]
  scope_note: string
  truncated: boolean
}
const value = (v: unknown) => v == null ? 'Not recorded' : String(v)
const rating = (v: number | null) => v === null ? 'Not recorded' : v.toFixed(2)
const itemName = (item: QItem) => Q12_SHORT[item.question_id] ?? item.text

interface CompanyComparison {
  mean_score: number | null
  difference_pct: number | null
  included_mean_count: number
}
const roundedPercent = (comparison: CompanyComparison | null | undefined) =>
  comparison?.difference_pct == null ? null : Number(comparison.difference_pct.toFixed(1))
const percentText = (percent: number | null) => percent === null ? 'unavailable' : `${percent > 0 ? '+' : ''}${percent === 0 ? '0.0' : percent.toFixed(1)}%`
function companyDescription(comparison: CompanyComparison | null | undefined, questionCount = 1) {
  const mean = comparison?.mean_score
  const coverage = questionCount > 1 && comparison ? `; ${comparison.included_mean_count} of ${questionCount} company question means available` : ''
  return `Same-wave company mean: ${mean == null ? 'unavailable' : rating(mean) + ' out of 5'}${coverage}. Difference from company: ${percentText(roundedPercent(comparison))}`
}
function CompanyMarker({comparison}: {comparison: CompanyComparison | null | undefined}) {
  return comparison?.mean_score == null ? null : <span className="q12-company-marker" aria-hidden="true"
    style={{bottom: `${comparison.mean_score / 5 * 100}%`}} />
}
function CompanyDelta({comparison, mean, category = false}: {
  comparison: CompanyComparison | null | undefined; mean: number | null; category?: boolean
}) {
  const percent = roundedPercent(comparison)
  const direction = percent === null || percent === 0 ? 'neutral' : percent > 0 ? 'up' : 'down'
  // Clear both the bar and its benchmark, including when the selected mean is lower.
  const top = Math.max(mean ?? 0, comparison?.mean_score ?? 0) / 5 * 100
  return <span className={`q12-bar-comparison${category ? ' q12-category-comparison' : ''}`} aria-hidden="true"
    style={{bottom: `max(36px, calc(${top}% + 12px))`}}>
    <span className={`q12-bar-delta q12-bar-delta-${direction}`}>
      {percent === null ? '—' : `${percent > 0 ? '▲ ' : percent < 0 ? '▼ ' : ''}${percentText(percent)}`}
    </span>
  </span>
}

function QuestionDetails({item, category}: {item: QItem; category: CategoryAggregate | undefined}) {
  const counts = [item.score_1_count, item.score_2_count, item.score_3_count, item.score_4_count, item.score_5_count]
  const distribution = item.response_distribution
  const percentages = distribution?.status === 'available' ? distribution.percentages : null
  const unavailable = distribution?.status === 'empty' ? 'No responses recorded for this question.'
    : distribution?.status === 'incomplete' ? 'Some response counts are not recorded; percentages are unavailable.'
    : distribution?.status === 'inconsistent' ? 'Recorded counts are inconsistent; percentages are unavailable.'
    : 'Response percentages are unavailable.'
  return <section className="q12-question-detail" data-motion-section aria-label="Selected question details">
    <div className="q12-question-heading" aria-live="polite" aria-atomic="true">
      <span key={item.question_id} className="q12-question-number">{item.question_id}</span>
      <div className="q12-question-context">
        <h4>{item.text}</h4>
        <p><span>{category?.label ?? 'Category unavailable'}</span><span className="q12-question-need">{item.engagement_need ?? 'Engagement need not recorded.'}</span></p>
      </div>
      <div className="q12-question-mean" role="group" aria-label={`${item.question_id} question mean: ${rating(item.mean_score)}`}>
        <strong>{item.mean_score === null ? '—' : rating(item.mean_score)}</strong><span>Item mean / 5</span>
      </div>
    </div>
    <div className="q12-distribution-heading"><h5>Response distribution</h5>
      <span>{item.response_count == null ? 'Item response total not recorded' : `${item.response_count.toLocaleString()} item response${item.response_count === 1 ? '' : 's'}`}</span>
    </div>
    {percentages ? <div key={item.question_id} className="q12-distribution-bar" aria-hidden="true">
      {percentages.map((percentage, index) => <span key={index} className={`q12-response-score q12-response-score-${index + 1}`} style={{width: `${percentage}%`}} />)}
    </div> : <p className="q12-distribution-unavailable">{unavailable}</p>}
    <div className="q12-distribution-footer">
    <span className="q12-distribution-endpoint" aria-hidden="true">1 · Strongly disagree</span>
    <ul className="q12-distribution-legend" aria-label={`${item.question_id} response counts and percentages`}>
      {counts.map((count, index) => <li key={index}>
        <span className={`q12-response-key q12-response-score q12-response-score-${index + 1}`} aria-hidden="true">{index + 1}</span>
        <span className="q12-sr-only">Score {index + 1}{index === 0 ? ', strongly disagree' : index === 4 ? ', strongly agree' : ''}: </span>
        <strong>{percentages ? `${percentages[index].toFixed(1)}%` : '—'}</strong>
        <span>{count == null ? 'Count not recorded' : `${count.toLocaleString()} response${count === 1 ? '' : 's'}`}</span>
      </li>)}
    </ul>
    <span className="q12-distribution-endpoint q12-distribution-endpoint-high" aria-hidden="true">5 · Strongly agree</span>
    </div>
  </section>
}

function ChangeBadge({delta, label}: {delta: number | null | undefined; label: string}) {
  // Direction follows the displayed precision, avoiding an upward "+0.00".
  const shown = delta == null ? null : Number(delta.toFixed(2))
  const direction = shown === null || shown === 0 ? 'neutral' : shown > 0 ? 'up' : 'down'
  const text = shown === null ? '—' : `${shown > 0 ? '+' : ''}${shown === 0 ? '0.00' : shown.toFixed(2)}`
  const description = `${label}: ${shown === null ? 'unavailable' : `${text} rating points`}`
  return <span className={`q12-change q12-change-${direction}`} role="img" aria-label={description} title={description}>
    <span aria-hidden="true">{shown === null ? '' : direction === 'up' ? '▲ ' : direction === 'down' ? '▼ ' : '– '}{text}</span>
  </span>
}

interface CategoryAggregate {
  category_id: string
  label: string
  question_ids: string[]
  mean_score: number | null
  included_mean_count: number
  company_comparison?: CompanyComparison | null
}
function CategoryRegion({category, items, selectedId, onSelect, showCompanyComparison}: {
  category: CategoryAggregate; items: QItem[]; selectedId: string; onSelect: (id: string) => void; showCompanyComparison: boolean
}) {
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const [pinned, setPinned] = useState(false)
  const expanded = hovered || focused || pinned
  const coverage = `${category.included_mean_count} of ${category.question_ids.length} question means available`
  const controlsId = useId()
  const categoryComparison = companyDescription(category.company_comparison, category.question_ids.length)
  return <div className={`q12-category q12-category-${category.category_id}`}
    style={{gridColumn: `span ${category.question_ids.length}`}}
    onPointerEnter={e => { if (e.pointerType !== 'touch') setHovered(true) }}
    onPointerLeave={() => setHovered(false)}
    onFocus={() => setFocused(true)}
    onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) { setFocused(false); setPinned(false) } }}>
    <button className="q12-category-control" aria-expanded={expanded} aria-controls={controlsId}
      aria-describedby={showCompanyComparison ? `${controlsId}-comparison` : undefined}
      aria-label={`${category.label} category mean: ${category.mean_score === null ? 'unavailable' : rating(category.mean_score) + ' out of 5'}. ${coverage}`}
      title={showCompanyComparison ? `${coverage}. ${categoryComparison}` : coverage} onClick={() => { setPinned(!pinned); if (pinned) { setFocused(false); setHovered(false) } }}>
      {category.label}<span aria-hidden="true"> {expanded ? '−' : '+'}</span>
    </button>
    {showCompanyComparison && <span className="q12-sr-only" id={`${controlsId}-comparison`}>{categoryComparison}</span>}
    <div className="q12-category-plot">
      <div className="q12-category-aggregate" hidden={expanded} aria-hidden="true">
        <span className={`q12-column-fill${category.mean_score === null ? ' q12-missing' : ''}`}
          style={{height: `${(category.mean_score ?? 0) / 5 * 100}%`}}>
          <span className="q12-column-value">{category.mean_score === null ? '—' : rating(category.mean_score)}</span>
        </span>
        {showCompanyComparison && <><CompanyMarker comparison={category.company_comparison} />
        <CompanyDelta comparison={category.company_comparison} mean={category.mean_score} category /></>}
      </div>
      <div id={controlsId} className="q12-category-items"
        style={{gridTemplateColumns: `repeat(${category.question_ids.length}, minmax(0, 1fr))`}}>
        {category.question_ids.map(id => {
          const tick = <span key={id} className="q12-column-id">{id}</span>
          if (!expanded) return tick
          const r = items.find(item => item.question_id === id)
          if (!r) return <div key={id} className="q12-column q12-absent" aria-label={`${id}: no recorded question`}>
            <span className="q12-column-track"><span className="q12-column-fill q12-missing" style={{height: 0}}><span className="q12-column-value">—</span></span></span>
            {tick}
          </div>
          return <button key={id} className="q12-column" aria-pressed={selectedId === id}
            aria-describedby={showCompanyComparison ? `${controlsId}-${id}-comparison` : undefined}
            aria-label={`${id} ${itemName(r)}: ${rating(r.mean_score)}${r.mean_score === null ? '' : ' out of 5'}`}
            title={showCompanyComparison ? `${r.text} — ${companyDescription(r.company_comparison)}` : r.text} onClick={() => onSelect(id)}>
            <span className="q12-column-track"><span className={`q12-column-fill${r.mean_score === null ? ' q12-missing' : ''}`} style={{height: `${(r.mean_score ?? 0) / 5 * 100}%`}}>
              <span className="q12-column-value">{r.mean_score === null ? '—' : rating(r.mean_score)}</span>
            </span>{showCompanyComparison && <><CompanyMarker comparison={r.company_comparison} /><CompanyDelta comparison={r.company_comparison} mean={r.mean_score} /></>}</span>
            {tick}
            {showCompanyComparison && <span className="q12-sr-only" id={`${controlsId}-${id}-comparison`}>{companyDescription(r.company_comparison)}</span>}
            {r.mean_score !== null && <meter className="q12-sr-only" aria-label={`${id} mean rating`} min={0} max={5} value={r.mean_score} />}
          </button>
        })}
      </div>
    </div>

  </div>
}

export default function TeamOverview({actorId}: {actorId: number}) {
  return <ScopedOverview key={actorId} actorId={actorId} />
}

function ScopedOverview({actorId}: {actorId: number}) {
  const [data, setData] = useState<Engagement | null>(null)
  const [error, setError] = useState('')
  const [group, setGroup] = useState('')
  const [wave, setWave] = useState('')
  const [qid, setQid] = useState('Q01')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const c = new AbortController()
    setError('')
    setData(null)
    void demoRequest<Engagement>('/manager/engagement', actorId, c.signal).then(d => {
      if (!c.signal.aborted) {
        setData(d)
        setGroup(String((d.groups.find(g => g.group_type === 'Team') ?? d.groups[0])?.group_id ?? ''))
        setWave(String(d.surveys[0]?.survey_id ?? ''))
        setQid('Q01')
      }
    }).catch(e => { if (!c.signal.aborted) setError(e.message) })
    return () => c.abort()
  }, [actorId, retry])

  const page = useRef<HTMLElement>(null)
  useLayoutEffect(() => observeOverviewSections(page.current), [data, group, wave])

  if (error) return <p role="alert" className="error">{error}<button onClick={() => setRetry(x => x + 1)}>Retry engagement</button></p>
  if (!data) return <p role="status">Loading group engagement…</p>

  const result = data.results.find(r => String(r.group_id) === group && String(r.survey_id) === wave)
  const selected = result?.items.find(r => r.question_id === qid) ?? result?.items[0]
  const groupInfo = data.groups.find(g => String(g.group_id) === group)
  const survey = data.surveys.find(s => String(s.survey_id) === wave)
  const engagementMean = result?.engagement_mean ?? null
  const companyGroup = data.groups.find(g => g.group_type === 'Company')
  const companyMean = data.results.find(r => r.group_id === companyGroup?.group_id && String(r.survey_id) === wave)?.engagement_mean ?? null
  const viewingCompany = groupInfo?.group_type === 'Company'
  const responseCount = result?.items.find(item => item.response_count != null)?.response_count ?? null
  const previousSurvey = data.surveys.find(s => s.survey_id === result?.previous_survey_id)
  const items = (ids: string[]) => ids.flatMap(id => result?.items.filter(r => r.question_id === id) ?? [])
  const summaryItems = (ids: string[]) => items(ids).length ? <ul className="q12-summary-items">
    {items(ids).map(r => <li key={r.question_id}><button onClick={() => setQid(r.question_id)}>
      <span><strong>{r.question_id}</strong> {itemName(r)}</span>{' '}<b>{rating(r.mean_score)}</b>
    </button></li>)}
  </ul> : <p className="muted">No qualifying items recorded.</p>

  return <section ref={page} className="team-overview detail-panel tab-content" aria-label="Team Overview">
    <header className="q12-header">
      <div><p className="q12-kicker">Team Overview · Survey records</p><h2>Team Performance &amp; Engagement</h2></div>
      <div className="q12-section-switch" role="group" aria-label="Team overview sections">
        <button type="button" aria-pressed="true">Engagement (Q12)</button>
        <button type="button" disabled title="Performance · coming soon">Performance</button>
      </div>
    </header>
    <div className="q12-body">
      {data.truncated && <p className="q12-notice">Showing at most 2,400 result rows; some groups or waves may be incomplete.</p>}
      {!data.surveys.length ? <p className="empty">No accessible survey results are recorded.</p> : <>
        <div className="q12-controls">
          <label>Group<select value={group} onChange={e => setGroup(e.target.value)}>{data.groups.map(g => <option key={g.group_id} value={g.group_id}>{g.group_type}: {g.group_name}</option>)}</select></label>
          <label>Survey wave<select value={wave} onChange={e => setWave(e.target.value)}>{data.surveys.map((s, index) => <option key={s.survey_id} value={s.survey_id}>{s.reporting_period}{index === 0 ? ' (most recent)' : ''}</option>)}</select></label>
        </div>
        {!result || !selected ? <p className="empty">No recorded results for this group and wave.</p> : <>
          <div className="q12-dashboard">
            <section className="q12-spotlight" data-motion-section aria-label="Engagement Mean">
              <p className="q12-kicker">{groupInfo?.group_name} · {survey?.reporting_period}</p>
              <h3>Engagement Mean</h3>
              <div className="q12-gauge">
                <svg viewBox="0 0 240 140" aria-hidden="true">
                  <path className="q12-gauge-track" d="M 20 120 A 100 100 0 0 1 220 120" pathLength="100" />
                  {engagementMean !== null && <path key={`${group}:${wave}`} className="q12-gauge-fill" d="M 20 120 A 100 100 0 0 1 220 120" pathLength="100" strokeDasharray={`${engagementMean / 5 * 100} 100`} />}
                </svg>
                <div className="q12-gauge-value">
                  {engagementMean === null ? <strong className="q12-unavailable">{rating(null)}</strong> :
                    <strong key={`${group}:${wave}`} style={{'--q12-mean-hundredths': Math.round(Number(rating(engagementMean)) * 100)} as CSSProperties}>
                      <span className="q12-mean-result">{rating(engagementMean)}</span>
                      <span className="q12-mean-counter" aria-hidden="true" />
                    </strong>}
                  <span>Grand mean · out of 5</span>
                </div>
                <div className="q12-gauge-change">
                  <ChangeBadge delta={result.previous_mean_delta} label={previousSurvey ? `Change since ${previousSurvey.reporting_period}` : 'Change from previous wave'} />
                  <small>{previousSurvey ? `since ${previousSurvey.reporting_period}` : 'Previous comparison unavailable'}</small>
                </div>
              </div>
              <dl className={`q12-item-stats${viewingCompany ? ' q12-single-stat' : ''}`}>
                {!viewingCompany && <div className="q12-company-stat"><dt>Company mean</dt><dd className="q12-company-value">
                  <span className={`q12-company-score${companyMean === null ? ' q12-unavailable' : ''}`}>{rating(companyMean)}</span>
                  <ChangeBadge delta={result.company_mean_delta} label="Selected group minus company" />
                </dd></div>}
                <div><dt>Survey responses</dt><dd className={responseCount === null ? 'q12-unavailable' : undefined}>{value(responseCount)}</dd><small>{viewingCompany ? 'Wave-wide total' : 'Team-wide total'}</small></div>
              </dl>
              <p className="q12-aggregate-note">Average of the recorded question means for this group and wave. Missing means are excluded; each question has equal weight.</p>
            </section>
            <section className="q12-chart-panel" aria-label="Q12 mean ratings on a scale of zero to five">
              <div className="q12-chart-heading"><h3>Engagement by Category</h3><span>Hover over a category to reveal its questions.</span></div>
              {!viewingCompany && <p className="q12-company-legend"><span aria-hidden="true" /> Company average · same wave. Arrows show % difference.</p>}
              <div className="q12-chart-layout" data-motion-section>
                <div className="q12-y-axis" aria-hidden="true">
                  {[1, 2, 3, 4, 5].map(tick => <span key={tick} style={{bottom: `${tick / 5 * 100}%`}}>{tick}</span>)}
                </div>
              <div className="q12-chart-scroll" role="region" aria-label="Interactive Q12 chart" tabIndex={0}>
                <div className="q12-columns">
                  {result.category_aggregates?.length ? result.category_aggregates.map(category =>
                    <CategoryRegion key={`${actorId}:${group}:${wave}:${category.category_id}`} category={category}
                      items={result.items} selectedId={selected.question_id} onSelect={setQid} showCompanyComparison={!viewingCompany} />)
                    : <p className="q12-categories-unavailable">Category aggregates unavailable. Question details remain available below.</p>}
                </div>
              </div>
              </div>
              <QuestionDetails item={selected} category={result.category_aggregates?.find(category => category.question_ids.includes(selected.question_id))} />
            </section>
          </div>

          {groupInfo?.group_type === 'Team' ? <TeamTakeaways key={`${group}:${wave}`} actor={actorId} group={Number(group)} survey={Number(wave)}
            onSelect={setQid} items={result.items.map(item => item.question_id)} /> : <>
          <div className="q12-insights-heading"><h3>Main Takeaways</h3><span className="q12-beta">Recorded summaries</span></div>

          </>}
          <details className="q12-records">
            <summary>Survey results <span>Item details, distributions and stored metadata</span></summary>
            <div className="table-scroll" role="region" aria-label="Q12 survey results" tabIndex={0}><table><thead><tr><th>Item</th><th>Statement</th><th>Need</th><th>Mean</th><th>% gave 5</th><th>Synthetic benchmark %</th><th>Responses</th><th>Counts 1 / 2 / 3 / 4 / 5</th><th>Stored suppression flag</th></tr></thead>
              <tbody>{result.items.map(r => <tr key={r.question_id}><td>{r.question_id}</td><td>{r.text}</td><td>{value(r.engagement_need)}</td><td>{rating(r.mean_score)}</td><td>{rating(r.top_box_pct)}</td><td>{value(r.benchmark_pct)}</td><td>{value(r.response_count)}</td><td>{[r.score_1_count, r.score_2_count, r.score_3_count, r.score_4_count, r.score_5_count].map(value).join(' / ')}</td><td>{r.is_suppressed ? 'Yes' : 'No'}</td></tr>)}</tbody></table></div>
          </details>
        </>}
      </>}
      <footer className="q12-coverage"><small><strong>Data coverage</strong> · Q12 results are only visible for test groups with at least five valid responses.</small>
      <small>Q12 wording and discussion material © Gallup, Inc.</small></footer>
    </div>
  </section>
}
