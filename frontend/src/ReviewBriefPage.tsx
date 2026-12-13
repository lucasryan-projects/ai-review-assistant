import { useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode, RefObject } from 'react'
import { ApiError } from './api/demo'
import BrandMark from './BrandMark'
import BriefSourceReferences, { readableField, readValue } from './BriefSourceReferences'
import { describeEdit, readBrief, useBriefEditor } from './useBriefEditor'
import { formatEvidenceDates } from './reviewBrief'
import type { BriefBlock, BriefDestination, BriefEntry, BlockType, DrawerBrief, OverviewMetric, ReviewBrief } from './reviewBrief'

const entryLabels = {
  performance_finding: 'Performance finding', supporting_observation: 'Supporting observation',
  engagement_insight: 'Engagement insight', discussion_question: 'Discussion question', proposed_action: 'Proposed action',
}
const blockLabels = {paragraph: 'Paragraph', heading: 'Heading', bullet: 'Bullet item'}
const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeZone: 'UTC'})
export type BriefExitGuard = RefObject<((leave: () => void) => void) | null>

function moveItem<T>(items: T[], index: number, direction: number) {
  const ordered = [...items]
  const [item] = ordered.splice(index, 1)
  ordered.splice(index + direction, 0, item)
  return ordered
}

function ItemActions({label, index, count, move, remove}: {
  label: string; index: number; count: number; move: (direction: number) => void; remove: () => void
}) {
  return <div className="brief-actions">
    <button className="secondary" aria-label={`Move ${label} up`} disabled={index === 0} onClick={() => move(-1)}>Move up</button>
    <button className="secondary" aria-label={`Move ${label} down`} disabled={index === count - 1} onClick={() => move(1)}>Move down</button>
    <button className="secondary" aria-label={`Remove ${label}`} onClick={remove}>Remove</button>
  </div>
}

function SavedBlocks({blocks}: {blocks: BriefBlock[]}) {
  const content: ReactNode[] = []
  let bullets: BriefBlock[] = []
  function finishList() {
    if (!bullets.length) return
    content.push(<ul key={bullets[0].block_id}>{bullets.map(block =>
      <li key={block.block_id} className="preserve-lines">{block.display_text}</li>)}</ul>)
    bullets = []
  }
  for (const block of blocks) {
    if (block.type === 'bullet') bullets.push(block)
    else {
      finishList()
      content.push(block.type === 'heading'
        ? <h4 key={block.block_id} className="preserve-lines">{block.display_text}</h4>
        : <p key={block.block_id} className="preserve-lines">{block.display_text}</p>)
    }
  }
  finishList()
  return <>{content}</>
}

function SectionEditor({section, change, blockKey}: {
  section: ReviewBrief['sections'][number]; change: (blocks: BriefBlock[], immediate?: boolean) => void
  blockKey: (id: string) => string
}) {
  const {blocks, title} = section
  const root = useRef<HTMLDivElement>(null)
  const focusId = useRef<string | null>(null)
  useLayoutEffect(() => {
    if (focusId.current === null) return
    const inputs = root.current?.querySelectorAll<HTMLTextAreaElement>('textarea')
    const destination = [...(inputs ?? [])].find(input => input.dataset.block === focusId.current)
    const control = destination ?? root.current?.querySelector<HTMLButtonElement>('button[data-add]')
    control?.focus()
    focusId.current = null
  }, [blocks])

  function add(type: BlockType) {
    focusId.current = 'local-' + crypto.getRandomValues(new Uint32Array(4)).join('-')
    change([...blocks, {block_id: focusId.current, origin: 'manager', type, display_text: ''}], true)
  }

  return <div ref={root}>
    {blocks.map((block, index) => {
      const id = blockKey(block.block_id)
      const label = `${blockLabels[block.type ?? 'paragraph']} ${index + 1}`
      return <div className="brief-block" key={id}>
        <label>{label}
          <textarea data-block={id} rows={block.type === 'paragraph' ? 3 : 2} value={block.display_text}
            onChange={event => change(blocks.map(item => item === block ? {...item, display_text: event.target.value} : item))}/>
        </label>
        <ItemActions label={label} index={index} count={blocks.length} move={direction => {
          focusId.current = id
          change(moveItem(blocks, index, direction), true)
        }} remove={() => {
          const next = blocks[index + 1] ?? blocks[index - 1]
          focusId.current = next ? blockKey(next.block_id) : ''
          change(blocks.filter(item => item !== block), true)
        }}/>
      </div>
    })}
    <div className="brief-actions">{(Object.keys(blockLabels) as BlockType[]).map(type =>
      <button key={type} data-add className="secondary" aria-label={`Add ${blockLabels[type].toLowerCase()} to ${title}`}
        onClick={() => add(type)}>Add {blockLabels[type].toLowerCase()}</button>)}</div>
  </div>
}

function Metric({metric, target}: {metric: OverviewMetric; target: BriefDestination}) {
  const owner = {metric_key: metric.key}
  return <details className="source">
    <summary>{readableField(metric.key)} · {readValue(metric.value)}{metric.value !== null && metric.unit && ` (${metric.unit})`}</summary>
    <p>{metric.definition}</p>
    <dl className="record-fields">
      <div><dt>As of</dt><dd>{metric.as_of}</dd></div>
      {Object.entries(metric.coverage).map(([key, value]) =>
        <div key={key}><dt>{readableField(key)}</dt><dd>{readValue(value)}</dd></div>)}
      {metric.numerator != null && <div><dt>Numerator</dt><dd>{metric.numerator}</dd></div>}
      {metric.denominator != null && <div><dt>Denominator</dt><dd>{metric.denominator}</dd></div>}
      {metric.exclusions && Object.entries(metric.exclusions).map(([key, count]) =>
        <div key={key}><dt>Excluded · {readableField(key)}</dt><dd>{count}</dd></div>)}
    </dl>
    {metric.missing_reason && <p>{metric.missing_reason}</p>}
    <BriefSourceReferences sources={metric.sources} owner={owner} target={target}/>
    {metric.comparator && <div>
      <p><strong>Comparator</strong> · {metric.comparator.period} · {metric.comparator.value} {metric.unit}</p>
      <BriefSourceReferences sources={metric.comparator.sources} owner={owner} target={target}/>
    </div>}
  </details>
}

function Evidence({entry, intendedTitle, target, children, change, index}: {
  entry: BriefEntry; intendedTitle?: string; target: BriefDestination; children?: ReactNode
  change?: (text: string) => void; index: number
}) {
  const scope = entry.claim_scope
  const context = []
  if (scope.level === 'group') {
    context.push(entry.sources.some(source => source.category === 'q12_results') ? 'Q12 group context' : 'Group context',
      scope.group_name, scope.group_type, scope.wave && `Wave ${scope.wave}`)
    if (scope.period !== 'unspecified') context.push(`Coverage ${scope.period === 'all_time' ? 'all time' : scope.period}`)
  }
  return <li className="brief-entry">
    <strong>{entryLabels[entry.type]}{scope.level === 'suggestion' && ' (suggestion)'}</strong>
    {entry.display_text !== entry.original_text && <small className="brief-edited">Edited</small>}
    {context.length > 0 && <p className="muted">{formatEvidenceDates(context.filter(Boolean).join(' · '))}</p>}
    {change ? <label>Evidence {index + 1} display text
      <textarea data-entry={entry.entry_id} rows={3} value={entry.display_text} onChange={event => change(event.target.value)}/>
    </label> : <blockquote className="preserve-lines">{formatEvidenceDates(entry.display_text)}</blockquote>}
    {children}
    <details><summary>Original AI text</summary><p className="preserve-lines">{formatEvidenceDates(entry.original_text)}</p></details>
    {intendedTitle && <p>Intended section · {intendedTitle}</p>}
    {entry.sources.length ? <BriefSourceReferences sources={entry.sources} owner={{entry_id: entry.entry_id}} target={target}/>
      : <small>No source records attached.</small>}
  </li>
}

type Editor = ReturnType<typeof useBriefEditor>
function Document({editor, target, editing, leaving}: {
  editor: Editor; target: BriefDestination; editing: boolean; leaving: boolean
}) {
  const brief = editor.saved.state === 'approved' ? editor.saved : editor.brief
  const overview = brief.overview
  const evidenceHeading = useRef<HTMLHeadingElement>(null)
  const evidenceList = useRef<HTMLOListElement>(null)
  const evidenceToFocus = useRef<string | null>(null)
  useLayoutEffect(() => {
    if (!evidenceToFocus.current) return
    const inputs = evidenceList.current?.querySelectorAll('textarea')
    if (inputs) [...inputs].find(input => input.dataset.entry === evidenceToFocus.current)?.focus()
    evidenceToFocus.current = null
  }, [brief.evidence])

  const sections = [
    {key: 'overview', title: 'Employee Overview', origin: 'Deterministic overview', content: <>
      {editing ? <label>Overview display text
        <textarea rows={5} value={overview.display_text} onChange={event => editor.change({kind: 'overview', text: event.target.value})}/>
      </label> : <p className="preserve-lines">{overview.display_text}</p>}
      {overview.display_text !== overview.original_text && <small className="brief-edited">Display text edited</small>}
      <details><summary>Original deterministic overview and frozen metrics</summary>
        <p className="preserve-lines">{overview.original_text}</p>
        <p className="muted">Snapshot as of {overview.as_of} · Template {overview.template_version}</p>
        {overview.metrics.map(metric => <Metric key={metric.key} metric={metric} target={target}/>)}
      </details>
    </>},
    ...brief.sections.map(section => ({...section, origin: 'Manager assessment', content: editing
      ? <SectionEditor section={section} blockKey={editor.blockKey}
        change={(blocks, immediate) => editor.change({kind: 'section', section: section.key, blocks}, immediate)}/>
      : <SavedBlocks blocks={section.blocks}/>})),
    {key: 'evidence', title: 'Evidence from Gallup Again', origin: 'Manager-selected AI evidence',
      content: brief.evidence.length ? <ol className="brief-entries" ref={evidenceList}>{brief.evidence.map((entry, index) =>
        <Evidence key={entry.entry_id} entry={entry} index={index} target={target}
          intendedTitle={brief.sections.find(s => s.key === entry.intended_section)?.title}
          change={editing ? text => editor.change({kind: 'evidence', id: entry.entry_id, text}) : undefined}>
          {editing && <ItemActions label={`evidence ${index + 1}`} index={index} count={brief.evidence.length}
            move={direction => {
              const ids = moveItem(brief.evidence.map(item => item.entry_id), index, direction)
              evidenceToFocus.current = entry.entry_id
              editor.change({kind: 'order', ids}, true)
            }} remove={() => {
              editor.change({kind: 'remove', id: entry.entry_id}, true)
              evidenceHeading.current?.focus()
            }}/>}
        </Evidence>
      )}</ol> : <small>No evidence collected.</small>},
  ]
  return <>
    <p className="brief-byline"><strong>{brief.employee_label}</strong> · {
      dateFormat.formatRange(new Date(brief.period.start), new Date(brief.period.end))
    } · {brief.state === 'approved' ? 'Approved' : 'Draft'}</p>
    <div className="brief-layout">
      <nav aria-label="Document outline"><ol>{sections.map(section => <li key={section.key}>
        <a href={'#brief-' + section.key} onClick={event => {
          event.preventDefault()
          document.getElementById('brief-' + section.key)?.focus()
        }}>{section.title}</a>
      </li>)}</ol></nav>
      <article aria-label="Brief document" inert={leaving}>{sections.map(section =>
        <section key={section.key} aria-labelledby={'brief-' + section.key}>
          <p className="eyebrow">{section.origin}</p>
          <h3 id={'brief-' + section.key} tabIndex={-1} ref={section.key === 'evidence' ? evidenceHeading : undefined}>
            {section.key === 'evidence' && <BrandMark/>}{section.title}
          </h3>
          {section.content}
        </section>)}</article>
    </div>
  </>
}

function drawerBrief(brief: ReviewBrief | null): DrawerBrief | null {
  if (!brief) return null
  const {employee_id, review_session_id, brief_id, period, state, evidence} = brief
  return {
    employee_id, review_session_id, brief_id, period: {year: period.year}, state,
    evidence: evidence.map(({turn_id, candidate_id, entry_id}) => ({turn_id, candidate_id, entry_id})),
  }
}

function ReadyBrief({initial, target, onReturn, onDenied, exitGuard}: {
  initial: ReviewBrief; target: BriefDestination; onReturn: (brief: DrawerBrief | null) => void
  onDenied: () => void; exitGuard: BriefExitGuard
}) {
  const editor = useBriefEditor(initial, target, onDenied)
  const [editing, setEditing] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [blockedExit, setBlockedExit] = useState<(() => void) | null>(null)
  const leavingNow = useRef(false)
  const mounted = useRef(false)
  const recovery = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useLayoutEffect(() => { if (blockedExit) recovery.current?.focus() }, [blockedExit])
  useLayoutEffect(() => { if (!editor.dirty && blockedExit) setBlockedExit(null) }, [editor.dirty, blockedExit])

  function leave(continueTo: () => void, discardTo = continueTo) {
    if (leavingNow.current) return
    if (!editor.dirty && !editor.saving) {
      continueTo()
      return
    }
    leavingNow.current = true
    setLeaving(true)
    void editor.finish().then(done => {
      if (!mounted.current) return
      leavingNow.current = false
      if (done) continueTo()
      else {
        setLeaving(false)
        setBlockedExit(() => discardTo)
      }
    })
  }

  useLayoutEffect(() => {
    exitGuard.current = leave
    return () => { exitGuard.current = null }
  })

  const inaccessible = editor.problem === 'denied' || editor.problem === 'lost'
  const approved = editor.saved.state === 'approved'
  const busy = leaving || !!editor.performing
  const actionsDisabled = busy || !!editor.problem
  return <>
    <div className="brief-actions brief-tools">
      {!inaccessible && editor.saved.state === 'draft' &&
        <button className="primary" disabled={busy} onClick={() => setEditing(!editing)}>
          {editing ? 'Preview brief' : 'Edit brief'}
        </button>}
      {!inaccessible && <>
        {editor.saved.state === 'draft' ?
          <button className="secondary" disabled={actionsDisabled} onClick={() => {
            setEditing(false)
            void editor.perform('approval')
          }}>Approve brief</button> :
          <button className="secondary" disabled={actionsDisabled} onClick={() => void editor.perform('reopen')}>
            Reopen for editing
          </button>}
        <button className={approved ? 'primary' : 'secondary'} disabled={actionsDisabled || !approved}
          onClick={() => void editor.perform('pdf')}>Download PDF</button>
        <button className="secondary" disabled={actionsDisabled || !approved}
          onClick={() => void editor.perform('docx')}>Download Word</button>
      </>}
      <button className="secondary" disabled={busy} onClick={() => leave(
        () => onReturn(drawerBrief(editor.confirmed())), () => onReturn(null),
      )}>Return to Review Assistant</button>
      {!inaccessible && <span role="status">{editor.saving || leaving ? 'Saving…' : editor.performing === 'approval' ? 'Approving…' :
        editor.performing === 'reopen' ? 'Reopening…' : editor.performing ? 'Preparing download…' :
        editor.dirty ? 'Unsaved changes' : 'Saved'}</span>}
    </div>
    {inaccessible ? <p role="alert">{editor.problem === 'denied' ? 'Brief access unavailable.' :
      'The saved brief is unavailable. Return to the Review Assistant to start a new brief.'}</p> : <>
      {editor.saved.state === 'draft' && <p className="muted">Approve this brief to download it as Word or PDF.</p>}
      {editor.actionError && <p role="alert">{editor.actionError}</p>}
      {editor.problem && <div className="brief-recovery">
        <p role="alert">{editor.problem === 'conflict' ? 'The saved brief changed. Review the saved and local changes before reapplying.' :
          editor.needsRead ? 'Could not confirm the save. Check the saved brief before retrying.' :
          'The change could not be saved. Review the saved and local changes before retrying.'}</p>
        {!editor.needsRead && <div className="brief-comparisons">
          {editor.pending.map((edit, i) => <div key={i} className="brief-comparison">
            <h4>{edit.kind === 'section' ? editor.saved.sections.find(section => section.key === edit.section)?.title :
              edit.kind === 'overview' ? 'Employee Overview' : edit.kind === 'order' ? 'Evidence order' : 'Evidence entry'}</h4>
            {[false, true].map(local => <section key={String(local)}>
              <h5>{local ? 'Your change' : 'Currently saved'}</h5>
              <ol>{describeEdit(editor.saved, edit, local).map((text, j) =>
                <li className="preserve-lines" key={j}>{text || '(Blank)'}</li>)}</ol>
            </section>)}
          </div>)}
        </div>}
        <div className="brief-actions">
          {(editor.problem !== 'conflict' || editor.canReapply) &&
            <button className="secondary" disabled={editor.saving || leaving} onClick={editor.retry}>
              {editor.needsRead ? 'Check saved brief' : editor.problem === 'conflict' ? 'Reapply reviewed changes' : 'Retry save'}
            </button>}
          {editor.problem === 'conflict' && !editor.canReapply && <p>This change no longer matches the saved document.</p>}
          {!editor.needsRead && <button className="secondary" disabled={editor.saving || leaving}
            onClick={editor.discard}>Discard local changes</button>}
        </div>
      </div>}
      {blockedExit && <div ref={recovery} tabIndex={-1} className="brief-recovery">
        <p>Saving is blocked. Stay to recover your edits, or leave and discard local changes.</p>
        <div className="brief-actions">
          <button className="secondary" onClick={() => setBlockedExit(null)}>Stay with edits</button>
          <button className="secondary" disabled={editor.saving} onClick={blockedExit}>Leave and discard local changes</button>
        </div>
      </div>}
      <Document editor={editor} target={target} editing={editing && editor.saved.state === 'draft'} leaving={busy}/>
    </>}
  </>
}

type ReadState = {status: 'ready'; brief: ReviewBrief} | {status: 'loading' | 'lost' | 'denied' | 'failed'}
export default function ReviewBriefPage({target, onReturn, onDenied, exitGuard}: {
  target: BriefDestination | null; onReturn: (brief: DrawerBrief | null) => void; onDenied: () => void; exitGuard: BriefExitGuard
}) {
  const [result, setResult] = useState<ReadState>({status: 'loading'})
  const [attempt, setAttempt] = useState(0)
  const heading = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => { heading.current?.focus() }, [])
  useLayoutEffect(() => {
    if (!target) return
    const controller = new AbortController()
    void readBrief(target, controller.signal).then(brief => {
      if (!controller.signal.aborted) setResult({status: 'ready', brief})
    }).catch(error => {
      if (controller.signal.aborted) return
      const status = error instanceof ApiError ? error.status : 0
      if (status === 401 || status === 403) {
        onDenied()
        setResult({status: 'denied'})
      } else setResult({status: status === 404 || status === 410 ? 'lost' : 'failed'})
    })
    return () => controller.abort()
  }, [target, attempt, onDenied])
  return <section className="brief-page">
    <header><h2 tabIndex={-1} ref={heading}>Performance Review Brief</h2>
      {result.status !== 'ready' && <button className="secondary" onClick={() => onReturn(null)}>
        {target ? 'Return to Review Assistant' : 'Open Review Assistant'}
      </button>}
    </header>
    {target ? <>
      <small>Stored in memory. Reloading, inactivity or a server restart can end this workspace.</small>
      {result.status === 'loading' && <p role="status">Loading review brief…</p>}
      {result.status === 'denied' && <p role="alert">Brief access unavailable.</p>}
      {result.status === 'lost' && <p role="alert">The saved brief is unavailable. Return to the Review Assistant to start a new brief.</p>}
      {result.status === 'failed' && <p role="alert">Could not load the review brief. <button onClick={() => {
        setResult({status: 'loading'})
        setAttempt(n => n + 1)
      }}>Retry read</button></p>}
      {result.status === 'ready' && <ReadyBrief initial={result.brief} target={target} onReturn={onReturn} onDenied={onDenied} exitGuard={exitGuard}/>}
    </> : <p>Open the Review Assistant to start a brief for this employee.</p>}
  </section>
}
