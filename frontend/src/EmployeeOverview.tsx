import {observeOverviewSections} from './overviewMotion'
import {ConversationAgenda} from "./ConversationAgenda"
import {TeamInsight} from "./TeamInsight"
import {useEffect, useLayoutEffect, useRef, useState, type CSSProperties} from 'react'
import {demoRequest} from './api/demo'
import type {RecordItem} from './ManagerRecords'
import {theme} from '../config/theme'
import './EmployeeOverview.css'

interface RatingScale {minimum:number;maximum:number}
export interface OverviewData {
  as_of:string; year:number; goals:{completed:number;total:number}; training:{completed:number;total:number}
  delivery:{on_time:number;eligible:number;percent:number|null;missing_due:number;missing_completion:number;incomplete:number}
  reviews:RecordItem[]; latest:{record:RecordItem;changes:Record<string,number|null>;previous_period:string|null}|null
  heatmap_scale?:RatingScale|null
  goal_records:RecordItem[]; latest_task:RecordItem|null; outstanding_training:RecordItem[]; overdue_tasks:RecordItem[]; gaps:string[]
}
const overallRating = ['rating_overall', 'Overall score']
const competencyRatings = [
  ['rating_work_quality', 'Work quality'],
  ['rating_time_mgmt', 'Time management'],
  ['rating_comm', 'Communication'],
  ['rating_adapt', 'Adaptability'],
]
const reviewRatings = [...competencyRatings, overallRating]
const date=(v:unknown)=>typeof v==='string'?new Date(`${v.slice(0,10)}T12:00:00`).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'}):'Not recorded'

function heatmapColors(value:unknown, scale:RatingScale) {
  if(typeof value!=='number')return {backgroundColor:theme.color.surfaceSubtle,color:theme.color.textMuted}
  const position=Math.max(0,Math.min(1,(value-scale.minimum)/(scale.maximum-scale.minimum)))
  const rgb=[1,3,5].map(offset=>Math.round(
    parseInt(theme.color.lightBlue.slice(offset,offset+2),16)*(1-position)+
    parseInt(theme.color.primary.slice(offset,offset+2),16)*position))
  // Select text by actual relative luminance so every shade stays readable.
  const linear=rgb.map(v=>{const c=v/255;return c<=.04045?c/12.92:((c+.055)/1.055)**2.4})
  const luminance=linear[0]*.2126+linear[1]*.7152+linear[2]*.0722
  return {backgroundColor:`rgb(${rgb.join(', ')})`,color:luminance>.179?'#000000':'#ffffff'}
}

function ReviewHeatmap({reviews,scale,onRecord}:{reviews:RecordItem[];scale:RatingScale;onRecord:(id:string)=>void}) {
  const chronologicalReviews = [...reviews].reverse()
  const hasRatings=reviews.some(r=>reviewRatings.some(([key])=>typeof r.fields[key]==='number'))
  const label=(v:number)=>v.toLocaleString(undefined,{maximumFractionDigits:2})
  return <div className="overview-inset">
    <div className="overview-heatmap" role="region" aria-label="Historical review ratings" tabIndex={0}>
      {reviews.length === 0 ? <p>No quarterly reviews available.</p> : (
        <table>
          <thead><tr>
            <td />
            {chronologicalReviews.map(review => <th scope="col" key={review.record_id}
              aria-current={review === reviews[0] ? 'true' : undefined}>
              <button className="overview-record" onClick={() => onRecord(review.record_id)}>{review.title}</button>
            </th>)}
          </tr></thead>
          <tbody>{reviewRatings.map(([key, name]) => (
            <tr key={key} className={key === 'rating_overall' ? 'heatmap-overall' : undefined}>
              <th scope="row">{name}</th>
              {chronologicalReviews.map(review => {
                const score = review.fields[key]
                return <td key={review.record_id}>
                  <button className="heatmap-score" style={heatmapColors(score, scale)}
                    aria-label={`${review.title} ${name}: ${score ?? 'Not recorded'}`}
                    onClick={() => onRecord(review.record_id)}>{score ?? '—'}</button>
                </td>
              })}
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
    {hasRatings&&<div className="heatmap-legend" role="group" aria-label="Review rating color scale">
      <div className="heatmap-legend-labels"><span>Lower rating · {label(scale.minimum)}</span><span>Higher rating · {label(scale.maximum)}</span></div>
      <div className="heatmap-gradient" style={{background:`linear-gradient(to right, ${theme.color.lightBlue}, ${theme.color.primary})`}} aria-hidden="true"/>
      <p>Colors follow this employee’s rating range, with a minimum span of 1 point. Scores remain on the 1–5 scale.</p>
    </div>}
  </div>
}

function RatingBar({score, change, name}: {score: number | null; change?: number | null; name: string}) {
  const position = (rating: number) => Math.max(0, Math.min(100, (rating - 1) * 25))
  const current = score === null ? 0 : position(score)
  const previous = score === null || change == null ? current : position(score - change)
  const start = Math.min(previous, current)
  const width = Math.abs(previous - current)
  const direction = change == null || change === 0 ? 'neutral' : change > 0 ? 'positive' : 'negative'
  const description = change == null ? 'comparison unavailable' : change === 0 ? 'unchanged'
    : `${change > 0 ? 'increased' : 'decreased'} by ${Math.abs(change)} rating points`

  return <div className="rating-plot">
    <span className={`rating-change ${direction}`} aria-label={`${name}: ${description}`}
      style={{left: `clamp(0px, calc(${start + width / 2}% - var(--label-width) / 2), 100% - var(--label-width))`}}>
      {direction !== 'neutral' && <span aria-hidden="true">{direction === 'positive' ? '▲ ' : '▼ '}</span>}
      <span>{change == null ? '—' : `${change > 0 ? '+' : ''}${change} pts`}</span>
    </span>
    {score !== null && <div className="rating-bar" role="meter" aria-label={`${name} rating`}
      aria-valuemin={1} aria-valuemax={5} aria-valuenow={score}
      title={change == null ? undefined : `Previous rating: ${(score - change).toFixed(2)}`}>
      <span className="rating-series">
        <span className="rating-fill" style={{width: start + '%'}}/>
        {width > 0 && <span className={`rating-interval ${direction}`} style={{left: start + '%', width: width + '%'}}/>}
      </span>
    </div>}
  </div>
}

interface OverviewProps {
  actorId: number
  subjectId: number
  active?: boolean
  onAutoOpenAssistant?: () => void
  onRecord: (id: string) => void
  onOpenTasks: () => void
  onOpenGoals: () => void
}

export default function EmployeeOverview(props: OverviewProps) {
  return <OverviewContents key={`${props.actorId}-${props.subjectId}`} {...props}/>
}

function OverviewContents({actorId, subjectId, onRecord, onOpenTasks, onOpenGoals, onAutoOpenAssistant, active=true}: OverviewProps) {
  const dashboard = useRef<HTMLDivElement>(null)
  const [agendaReady, setAgendaReady] = useState(false)
  const [insightReady, setInsightReady] = useState(false)
  const [opened, setOpened] = useState(false)
  const [data,setData]=useState<OverviewData|null>(null),[error,setError]=useState(''),[retry,setRetry]=useState(0),[heatmap,setHeatmap]=useState(false)
  useEffect(()=>{const c=new AbortController();setData(null);setError('');setHeatmap(false)
    void demoRequest<OverviewData>(`/manager/reports/${subjectId}/overview`,actorId,c.signal).then(d=>{if(!c.signal.aborted)setData(d)}).catch(e=>{if(!c.signal.aborted)setError(e.message)})
    return()=>c.abort()
  },[actorId,subjectId,retry])
  useEffect(() => {
    if (!active) {
      setOpened(false)
      setAgendaReady(false)
    } else if ((data || error) && agendaReady && insightReady) {
      setOpened(true)
    }
  }, [active, data, error, agendaReady, insightReady])

  useLayoutEffect(() => opened ? observeOverviewSections(dashboard.current) : undefined, [opened, data])
  useEffect(() => {
    if (!opened || !data || !active || !onAutoOpenAssistant) return
    const timer = window.setTimeout(onAutoOpenAssistant, 1000)
    return () => window.clearTimeout(timer)
  }, [opened, data, active, onAutoOpenAssistant])

  function link(r:RecordItem,text=r.title){return <button className="overview-record" onClick={()=>onRecord(r.record_id)}>{text}</button>}
  function list(records:RecordItem[],kind:'goals'|'training'|'tasks') {return <ul className="overview-list">{records.map(r=><li key={r.record_id}><div>{link(r)}{kind==='goals'&&<small>{String(r.fields.complete_desc??'Outcome not recorded')}</small>}</div><span className="tag">{r.status??'Status not recorded'}</span><small>{kind==='goals'?`${r.fields.end_date ? "Planned end" : "Planned start"}: ${date(r.fields.end_date ?? r.fields.start_date)}`:`Due: ${date(r.fields.due_date)}`}</small></li>)}</ul>}
  return <>
    {active && !opened && <p className="empty" role="status">Loading employee overview…</p>}
    <div hidden={!opened}><div className="overview-dashboard" ref={dashboard}>
    {error&&<div role="alert" className="error">{error}<button onClick={()=>setRetry(x=>x+1)}>Retry dashboard</button></div>}
    {!data&&!error&&<p role="status">Loading dashboard metrics…</p>}
    {active && <ConversationAgenda actorId={actorId} subjectId={subjectId} onOpenGoals={onOpenGoals} onRecord={onRecord} onSettled={setAgendaReady}/>}
    {data&&<>
      <div className="overview-analytics">
        <section className="overview-card" data-motion-section><header><div><h3>Review History</h3><p>Recorded performance · 1–5 scale</p></div><div className="overview-toggle" aria-label="Review history view"><button aria-pressed={!heatmap} onClick={()=>setHeatmap(false)}>Latest Profile</button><button aria-pressed={heatmap} onClick={()=>setHeatmap(true)}>History Heatmap</button></div></header>
          {heatmap?<ReviewHeatmap reviews={data.reviews} scale={data.heatmap_scale??{minimum:1,maximum:5}} onRecord={onRecord}/>:<div className="overview-inset"><h4>Latest Performance Profile</h4><p className="muted">{data.latest?`${data.latest.record.title}${data.latest.previous_period?` vs. ${data.latest.previous_period}`:' · No previous comparable review'}`:'No unambiguous quarterly review available.'}</p>
          {reviewRatings.map(([key,name], index) => {
            const score = data.latest?.record.fields[key]
            const change = data.latest?.changes[key]
            return <div className={key === 'rating_overall' ? 'rating-row rating-overall' : 'rating-row'} key={key}>
              <span>{name}</span>
              <RatingBar score={typeof score === 'number' ? score : null} change={change} name={name}/>
              <button className="overview-record" disabled={score==null} onClick={()=>data.latest && onRecord(data.latest.record.record_id)}>{score??'—'}</button>
              {index === competencyRatings.length - 1 && <div className="rating-axis" aria-hidden="true">
                {[1, 2, 3, 4, 5].map(tick => <span key={tick}>{tick}</span>)}
              </div>}
            </div>
          })}</div>}
        </section>
        <section className="overview-card">
          <header><div><h3>Work &amp; Competencies</h3><p>Task completion rate and goal outcomes for {data.year}</p></div></header>
          <div className="overview-work">
            <section className="overview-inset delivery-summary" data-motion-section>
              <h4>Delivery Reliability</h4>
              <div className="delivery-dial" style={{'--delivery-angle': `${(data.delivery.percent ?? 0) * 3.6}deg`} as CSSProperties}>
                <div><strong>{data.delivery.percent === null ? '—' : `${data.delivery.percent}%`}</strong><small>On time</small></div>
              </div>
              <ul className="delivery-counts" aria-label="Delivery counts">
                <li className="tag">{data.delivery.on_time} on time</li>
                <li className="tag">{data.delivery.eligible - data.delivery.on_time - data.delivery.missing_completion} late</li>
                <li className="tag">{data.delivery.missing_completion} unknown</li>
              </ul>
              <button type="button" className="delivery-tasks-link" onClick={onOpenTasks} title="View Tasks in Records &amp; Documents">
                {data.delivery.eligible} completed {data.delivery.eligible === 1 ? 'task' : 'tasks'} due this year
              </button>
            </section>
            <section className="overview-inset goal-outcomes" data-motion-section>
              <h4>Goal Outcomes <small>{data.goals.completed} of {data.goals.total} completed</small></h4>
              <div className="goal-track"><progress aria-label="Goals completed" value={data.goals.completed} max={data.goals.total || 1}/></div>
              {!data.goal_records.length ? <p>No goals recorded for {data.year}.</p> : <>
                {list(data.goal_records.slice(0,1),'goals')}
                {data.goal_records.length > 1 && <details>
                  <summary>{data.goal_records.length - 1} more {data.goal_records.length === 2 ? 'goal' : 'goals'}</summary>
                  {list(data.goal_records.slice(1),'goals')}
                </details>}
              </>}
            </section>
          </div>
        </section>
      </div>
    </>}
    <TeamInsight actorId={actorId} subjectId={subjectId} onSettled={setInsightReady}/>
    {data&&<><section className="overview-card"><header><div><h3>Recent Activity</h3><p>Key updates and outstanding items · as of {date(data.as_of)}</p></div></header><div className="overview-activity" data-motion-section><section><h4>Most recently completed task</h4>{data.latest_task?<>{link(data.latest_task)}<p>Completed {date(data.latest_task.fields.complete_date)}</p></>:<p>No completed task with a recorded completion date.</p>}</section><section><h4>Training still outstanding</h4>{!data.outstanding_training.length?<p>No outstanding training.</p>:<>{list(data.outstanding_training.slice(0,2),'training')}{data.outstanding_training.length>2&&<details><summary>{data.outstanding_training.length-2} more training records</summary>{list(data.outstanding_training.slice(2),'training')}</details>}</>}</section><section><h4>Overdue assignments</h4>{!data.overdue_tasks.length?<p>No overdue assignments.</p>:<><p>{data.overdue_tasks.length} overdue {data.overdue_tasks.length===1?'task':'tasks'}</p>{list(data.overdue_tasks.slice(0,2),'tasks')}{data.overdue_tasks.length>2&&<details><summary>{data.overdue_tasks.length-2} more overdue tasks</summary>{list(data.overdue_tasks.slice(2),'tasks')}</details>}</>}</section></div></section>
    <details className="limitations"><summary>Metric definitions &amp; data coverage</summary><p>Current calendar year: {data.year}. Goals use overlapping planned periods; completion requires recorded Completed status, including cancelled and unknown statuses in total. Training uses assignment year, excluding Withdrawn. Delivery includes only all Complete tasks due this year. The percentage is unavailable if any lack a completion date; on time means completed on or before due date.</p><p>Delivery coverage: {data.delivery.missing_due} completed tasks without due dates (all years); {data.delivery.missing_completion} completed tasks due this year without completion dates (included in denominator, timing unknown); {data.delivery.incomplete} tasks without Complete status (all years). No eligible tasks means unavailable. Missing dates never imply lateness. Outstanding training spans all years and does not imply overdue. Review changes compare distinct available quarters in rating points.</p><ul>{data.gaps.map(g=><li key={g}>{g}</li>)}</ul></details></>}
    </div></div>
  </>
}
