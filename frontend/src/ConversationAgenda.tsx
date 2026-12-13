import {useEffect, useState} from 'react'
import {demoRequest} from './api/demo'

interface Narrative { narrative: string; source: string; period: string; record_id: string }
interface Agenda {
  employee_id: number
  manager_id: number
  narratives: Record<string, Narrative | null>
  can_view_goals: boolean
}

function AgendaHeadline({text}: {text: string}) {
  const characters = Array.from(text)
  const interval = Math.min(24, 1400 / characters.length)
  return <>
    <span className="agenda-readable-text">{text}</span>
    <span aria-hidden="true">{characters.map((character, index) =>
      <span className="agenda-character" key={index} style={{animationDelay: `${index * interval}ms`}}>{character}</span>
    )}</span>
  </>
}

export function ConversationAgenda({actorId, subjectId, onOpenGoals, onRecord, onSettled}: {
  onSettled: (ready: boolean) => void; actorId: number; subjectId: number; onOpenGoals: () => void; onRecord: (id: string) => void
}) {
  const [panel, setPanel] = useState<Agenda | null>(null)
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    const controller = new AbortController()
    void demoRequest<Agenda>(`/manager/reports/${subjectId}/insights/agenda`, actorId, controller.signal)
      .then(result => {
        if (!controller.signal.aborted && result?.manager_id === actorId && result.employee_id === subjectId)
          setPanel(result)
      }).catch(() => {}).finally(() => { if (!controller.signal.aborted) { setLoading(false); onSettled(true) } })
    return () => controller.abort()
  }, [actorId, subjectId, onSettled])
  const headline = panel?.narratives['agenda-headline']
  const cards = [['agenda-praise', 'Praise'], ['agenda-fix', 'Fix together'],
    ['agenda-support', subjectId === 62 ? 'She asked for' : 'Requested support']]
  return <section className="overview-card conversation-agenda" aria-label="Before you walk in">
    <h3>Before you walk in</h3>
    {loading ? <p role="status">Loading conversation agenda…</p> : <>
      <p className="agenda-headline">{headline && <span role="img" aria-label="AI-generated insight">✦ </span>}
        {headline ? <AgendaHeadline text={headline.narrative}/> : 'Conversation agenda unavailable.'}</p>
      {panel?.can_view_goals && <div className="agenda-goals">
        <strong>No goal is set for Q4 2026 yet.</strong>
        <button className="secondary motion-background" onClick={onOpenGoals}>{subjectId === 62 ? 'See her goals' : 'See goals'}</button>
      </div>}
      <div className="agenda-cards">{cards.map(([key, label]) => {
        const card = panel?.narratives[key]
        return <article key={key}><h4>{label}</h4><p>{card?.narrative ?? 'Insight unavailable.'}</p>
          {card && <button type="button" className="overview-record agenda-source"
            aria-label={`Open ${label} source: ${card.source} · ${card.period}`}
            onClick={() => onRecord(card.record_id)}>{card.source} · {card.period}</button>}</article>
      })}</div>
    </>}
  </section>
}
