import {useEffect, useState} from 'react'
import {demoRequest} from './api/demo'

interface TeamInsightArtifact {
  employee_id: number
  manager_id: number
  method: 'model' | 'template'
  narrative: string
  evidence: {source: string; period: string; display: {value: number; label: string}}
}

export function TeamInsight({actorId, subjectId, onSettled}: {actorId: number; subjectId: number; onSettled: (ready: boolean) => void}) {
  const [record, setRecord] = useState<TeamInsightArtifact | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    void demoRequest<TeamInsightArtifact | null>(
      `/manager/reports/${subjectId}/insights/team-q12`, actorId, controller.signal,
    ).then(result => {
      if (!controller.signal.aborted) setRecord(result)
    }).catch(() => {}).finally(() => { if (!controller.signal.aborted) onSettled(true) })
    return () => controller.abort()
  }, [actorId, subjectId, onSettled])
  if (!record || record.employee_id !== subjectId || record.manager_id !== actorId) return null
  const {display, period} = record.evidence
  return <aside className="team-insight" aria-label="Team engagement insight">
    <div className="team-insight-metric"><strong>{display.value.toFixed(2)}</strong><small>{display.label}</small></div>
    <p>
      {record.method === 'model' && <><span className="team-insight-star" role="img" aria-label="AI-generated insight">✦</span>{' '}</>}
      {record.narrative}
    </p>
    <small className="team-insight-source">Team Q12 · <span className="team-insight-period">{period}</span></small>
  </aside>
}
