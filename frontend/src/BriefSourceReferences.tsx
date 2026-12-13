import { useId, useLayoutEffect, useRef, useState } from 'react'
import { QuotedPassage } from './OrchestrationResults'
import { formatEvidenceDates } from './reviewBrief'
import { briefRequest } from './useBriefEditor'
import type { BriefDestination, SourceReference } from './reviewBrief'

type Owner = {metric_key: string} | {entry_id: string}
type Inspection = {source: SourceReference; detail: Record<string, unknown>}
type Preview = {status: 'loading' | 'failed'} | {status: 'ready'; value: Inspection}
export const readableField = (key: string) => key.replaceAll('_', ' ')

export function readValue(value: unknown): string {
  if (value == null) return 'Unavailable'
  if (Array.isArray(value)) return value.map(readValue).join(', ')
  if (typeof value === 'object') return Object.entries(value)
    .map(([field, content]) => `${readableField(field)} · ${readValue(content)}`).join(', ')
  return String(value)
}

function sourceContext(source: SourceReference) {
  const loc = source.locator
  return [source.record_id, loc && `${loc.field} [${loc.start}, ${loc.end})`, source.period].filter(Boolean).join(' · ')
}

const passageLabels: Readonly<Record<string, string>> = {
  manager_notes: 'Manager Note',
  reviews: 'Performance Review',
  self_assessments: 'Self-Assessment',
  feedback_survey_data: 'Feedback',
}

function evidenceSourceLabel(source: SourceReference) {
  const label = source.locator ? passageLabels[source.category] ?? 'Written evidence' : source.label
  return formatEvidenceDates([label, source.period].filter(Boolean).join(' · '))
}

export default function BriefSourceReferences({sources, owner, target}: {
  sources: SourceReference[]; owner: Owner; target: BriefDestination
}) {
  const [preview, setPreview] = useState<Preview | null>(null)
  const request = useRef<AbortController | null>(null)
  const invoker = useRef<HTMLButtonElement | null>(null)
  const panel = useRef<HTMLElement>(null)
  const panelId = useId()
  const evidence = 'entry_id' in owner
  const displayText = evidence ? formatEvidenceDates : (text: string) => text
  useLayoutEffect(() => () => request.current?.abort(), [])
  const open = preview !== null
  useLayoutEffect(() => { if (open) panel.current?.focus() }, [open])

  function close() {
    request.current?.abort()
    setPreview(null)
    invoker.current?.focus()
  }

  function inspect(source: SourceReference, button: HTMLButtonElement) {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    invoker.current = button
    setPreview({status: 'loading'})
    panel.current?.focus()
    void briefRequest<Inspection>(target, controller.signal, '/source-inspections', 'POST', {
      ...owner, record_id: source.record_id, ...(source.locator && {locator: source.locator}),
    }).then(value => {
      if (!controller.signal.aborted) setPreview({status: 'ready', value})
    }).catch(() => {
      if (!controller.signal.aborted) setPreview({status: 'failed'})
    })
  }

  if (!sources.length) return null
  return <>
    <ul aria-label="Source references">{sources.map((source, index) =>
      <li key={index}><button type="button" className="text-button brief-source-link" aria-controls={open ? panelId : undefined}
        onClick={e => inspect(source, e.currentTarget)}>{evidence ? evidenceSourceLabel(source)
          : `${source.label} · ${sourceContext(source)} · ${source.coverage_role}`}</button></li>)}</ul>
    {preview && <section className="answer-source-panel" tabIndex={-1} ref={panel} id={panelId} aria-label="Selected source"
      onKeyDown={event => { if (event.key === 'Escape') { event.stopPropagation(); close() } }}>
      {preview.status === 'loading' && <p role="status">Loading source…</p>}
      {preview.status === 'failed' && <p role="alert">This source is unavailable for inspection.</p>}
      {preview.status === 'ready' && <>
        <h4>{evidence ? evidenceSourceLabel(preview.value.source) : preview.value.source.label}</h4>
        {evidence ? preview.value.source.coverage_role === 'sample' && <p>Illustrative sample</p>
          : <p>{sourceContext(preview.value.source)} · {preview.value.source.coverage_role === 'sample' ? 'illustrative sample' : 'contributing row'}</p>}
        {typeof preview.value.detail.passage === 'string' && <QuotedPassage text={displayText(preview.value.detail.passage)}/>}
        <dl className="record-fields">{Object.entries(preview.value.detail).filter(([key]) => key !== 'passage').map(([key, value]) =>
          <div key={key}><dt>{readableField(key)}</dt><dd className="preserve-lines">{displayText(readValue(value))}</dd></div>)}</dl>
      </>}
      <button type="button" className="secondary" onClick={close}>Close source</button>
    </section>}
  </>
}
