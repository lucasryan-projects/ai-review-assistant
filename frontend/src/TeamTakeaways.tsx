import { useEffect, useState } from 'react'
import { getTeamInsights, type PreparedTeamSet } from './api/demo'
import { Q12_SHORT } from './q12'

const panels = { strengths: 'Strengths', focus: 'Focus area', watch: 'Watch next' } as const
const benchmarkLabels = new Map([
  ['department', 'points vs department'],
  ['company', 'points vs company'],
  ['department-favorable', 'percentage points favorable vs department'],
  ['company-favorable', 'percentage points favorable vs company'],
  ['department-unfavorable', 'percentage points unfavorable vs department'],
  ['company-unfavorable', 'percentage points unfavorable vs company'],
])
const messages = {
  loading: 'Loading saved interpretation…',
  missing: 'No current interpretation has been prepared.',
  error: 'The saved interpretation could not be loaded.',
  no_pattern: 'No clear pattern met the criteria for this panel.',
  insufficient: 'There is too little comparable evidence for this panel.',
}

export default function TeamTakeaways({actor, group, survey, onSelect, items}: {
  actor: number; group: number; survey: number; onSelect: (item: string) => void; items: string[]
}) {
  const [result, setResult] = useState<PreparedTeamSet | null>(null)
  const [state, setState] = useState<'loading' | 'missing' | 'error'>('loading')
  useEffect(() => {
    const controller = new AbortController()
    getTeamInsights(actor, group, survey, controller.signal).then(data => {
      if (controller.signal.aborted) return
      if (!data) setState('missing')
      else if (data.group_id === group && data.survey_id === survey && data.strengths && data.focus && data.watch) setResult(data)
      else setState('error')
    }).catch(() => { if (!controller.signal.aborted) setState('error') })
    return () => controller.abort()
  }, [actor, group, survey])

  return <>
    <div className="q12-insights-heading">
      <h3>{result?.method === 'model' && <span role="img" aria-label="Saved AI interpretation">✦ </span>}Main Takeaways</h3>
    </div>
    <div className="q12-insights" data-ready={Boolean(result)} aria-live="polite">
      {(Object.keys(panels) as (keyof typeof panels)[]).map(key => {
        const finding = result?.[key]
        return <section key={key} className="q12-insight" data-motion-section aria-label={panels[key]}>
          <p className="q12-kicker">{panels[key]}</p>
          {finding?.state === 'available' ? <>
            {finding.value !== null && <h4 className="q12-takeaway-metric">
              <strong>{finding.value > 0 && finding.reference && finding.reference !== 'selected team' ? '+' : ''}{finding.value.toFixed(finding.units === 'percent' ? 0 : 2)}</strong>
              {finding.units === 'percent' ? '' : ' '}{benchmarkLabels.get(finding.metric_id ?? '') ?? finding.label}
            </h4>}
            <p>{finding.narrative}</p>
            <div className="q12-item-chips q12-source-links">{[finding.item, finding.supporting_item].map(id => id && items.includes(id) &&
              <button key={id} className="motion-background" onClick={() => onSelect(id)} aria-label={`Explore ${id} ${Q12_SHORT[id] ?? ''}`}>{id} · {Q12_SHORT[id]}</button>)}</div>
            <small>{finding.evidence_level === 'preliminary' && 'Preliminary · limited evidence · '}</small>
          </> : <p>{messages[finding?.state ?? state]}</p>}
        </section>
      })}
    </div>
  </>
}
