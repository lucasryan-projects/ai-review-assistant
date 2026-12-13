import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ApiError, demoRequest } from './api/demo'
import { reviewBriefReadTimeoutMs } from './reviewBrief'
import type { BriefBlock, BriefDestination, ReviewBrief, SectionKey } from './reviewBrief'

export type BriefEdit =
  | {kind: 'overview'; text: string}
  | {kind: 'section'; section: SectionKey; blocks: BriefBlock[]}
  | {kind: 'evidence'; id: string; text: string}
  | {kind: 'remove'; id: string}
  | {kind: 'order'; ids: string[]}

const localBlock = (id: string) => id.startsWith('local-')
const slot = (edit: BriefEdit) => edit.kind === 'section' ? edit.section :
  edit.kind === 'evidence' || edit.kind === 'remove' ? edit.id : edit.kind
const sectionBlocks = (brief: ReviewBrief, section: SectionKey) =>
  brief.sections.find(item => item.key === section)?.blocks ?? []
const entry = (brief: ReviewBrief, id: string) => brief.evidence.find(item => item.entry_id === id)
const blockType = (block: BriefBlock) => block.type ?? 'paragraph'

export function briefRequest<T>(target: BriefDestination, signal: AbortSignal, suffix = '',
    method: 'GET' | 'PATCH' | 'PUT' | 'DELETE' | 'POST' = 'GET', body?: object,
    read?: (response: Response) => Promise<T>) {
  const path = `/manager/reports/${target.employeeId}/review-sessions/${target.review_session_id}/briefs/${target.brief_id}`
  return demoRequest<T>(path + suffix, target.actorId, signal, undefined, undefined, undefined, {
    method, body, read, timeoutMs: method === 'GET' ? reviewBriefReadTimeoutMs : undefined,
    headers: {'X-Review-Workspace': target.workspace},
  })
}

export async function readBrief(target: BriefDestination, signal: AbortSignal) {
  return checked(await briefRequest<ReviewBrief>(target, signal), target)
}

function checked(brief: ReviewBrief, target: BriefDestination) {
  if (brief.manager_id !== target.actorId || brief.employee_id !== target.employeeId || brief.period.year !== target.year ||
      brief.review_session_id !== target.review_session_id || brief.brief_id !== target.brief_id) {
    throw new ApiError(403, 'unavailable', 'Brief access unavailable.')
  }
  return brief
}

async function write(target: BriefDestination, signal: AbortSignal, edit: BriefEdit) {
  const request = (path: string, method: 'PATCH' | 'PUT' | 'DELETE', body?: object) =>
    briefRequest<ReviewBrief>(target, signal, path, method, body)
  switch (edit.kind) {
    case 'overview': return request('/overview', 'PATCH', {display_text: edit.text})
    case 'section': return request(`/sections/${edit.section}/blocks`, 'PUT', {blocks: edit.blocks.map(block => ({
      ...(!localBlock(block.block_id) && {block_id: block.block_id}), type: blockType(block), display_text: block.display_text,
    }))})
    case 'evidence': return request(`/evidence/${edit.id}`, 'PATCH', {display_text: edit.text})
    case 'remove': return request(`/evidence/${edit.id}`, 'DELETE')
    case 'order': return request('/evidence-order', 'PUT', {entry_ids: edit.ids})
  }
}

function project(brief: ReviewBrief, edit: BriefEdit): ReviewBrief {
  switch (edit.kind) {
    case 'overview': return {...brief, overview: {...brief.overview, display_text: edit.text}}
    case 'section': return {...brief, sections: brief.sections.map(section =>
      section.key === edit.section ? {...section, blocks: edit.blocks} : section)}
    case 'evidence': return {...brief, evidence: brief.evidence.map(item =>
      item.entry_id === edit.id ? {...item, display_text: edit.text} : item)}
    case 'remove': return {...brief, evidence: brief.evidence.filter(item => item.entry_id !== edit.id)}
    case 'order': {
      const byId = new Map(brief.evidence.map(item => [item.entry_id, item]))
      const ordered = edit.ids.flatMap(id => {
        const item = byId.get(id)
        byId.delete(id)
        return item ? [item] : []
      })
      return {...brief, evidence: [...ordered, ...byId.values()]}
    }
  }
}

function valid(brief: ReviewBrief, edit: BriefEdit) {
  if (brief.state !== 'draft') return false
  switch (edit.kind) {
    case 'overview': return true
    case 'section': return edit.blocks.every(block => localBlock(block.block_id) ||
      sectionBlocks(brief, edit.section).some(saved => saved.block_id === block.block_id))
    case 'evidence':
    case 'remove': return !!entry(brief, edit.id)
    case 'order': return brief.evidence.length === edit.ids.length && new Set(edit.ids).size === edit.ids.length &&
      brief.evidence.every(item => edit.ids.includes(item.entry_id))
  }
}

function confirms(before: ReviewBrief, saved: ReviewBrief, edit: BriefEdit) {
  switch (edit.kind) {
    case 'overview': return saved.overview.display_text === edit.text
    case 'section': {
      const stored = sectionBlocks(saved, edit.section)
      const previous = sectionBlocks(before, edit.section)
      return stored.length === edit.blocks.length && edit.blocks.every((block, index) => {
        const item = stored[index]
        return blockType(item) === blockType(block) && item.display_text === block.display_text && (localBlock(block.block_id)
          ? previous.every(old => old.block_id !== item.block_id) : item.block_id === block.block_id)
      })
    }
    case 'evidence': return entry(saved, edit.id)?.display_text === edit.text
    case 'remove': return !entry(saved, edit.id)
    case 'order': return saved.evidence.length === edit.ids.length && saved.evidence.every((item, i) => item.entry_id === edit.ids[i])
  }
}

function savedValue(brief: ReviewBrief, edit: BriefEdit) {
  switch (edit.kind) {
    case 'overview': return brief.overview.display_text
    case 'section': return sectionBlocks(brief, edit.section)
    case 'evidence':
    case 'remove': return entry(brief, edit.id)?.display_text
    case 'order': return brief.evidence.map(item => item.entry_id)
  }
}

function changed(before: ReviewBrief, saved: ReviewBrief, edit: BriefEdit) {
  return before.state !== saved.state || JSON.stringify(savedValue(before, edit)) !== JSON.stringify(savedValue(saved, edit))
}

export function describeEdit(brief: ReviewBrief, edit: BriefEdit, local: boolean): string[] {
  switch (edit.kind) {
    case 'overview': return [local ? edit.text : brief.overview.display_text]
    case 'section': return (local ? edit.blocks : sectionBlocks(brief, edit.section)).map(block =>
      `${blockType(block)} · ${block.display_text}`)
    case 'evidence': return local ? [edit.text] : [entry(brief, edit.id)?.display_text ?? 'Entry unavailable.']
    case 'remove': return local ? ['Remove this evidence entry.'] : [entry(brief, edit.id)?.display_text ?? 'Entry removed.']
    case 'order': return local ? edit.ids.map(id => entry(brief, id)?.display_text ?? 'Entry unavailable.') :
      brief.evidence.map(item => item.display_text)
  }
}

type Problem = 'failed' | 'conflict' | 'denied' | 'lost'
type DownloadFormat = 'pdf' | 'docx'
type Transition = 'approval' | 'reopen'
type BriefAction = Transition | DownloadFormat
const contentTypes: Record<DownloadFormat, string> = {
  pdf: 'application/pdf', docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
const quietPeriodMs = 500

export function useBriefEditor(initial: ReviewBrief, target: BriefDestination, onDenied: () => void) {
  const current = useRef(initial)
  const queue = useRef<BriefEdit[]>([])
  const sent = useRef<BriefEdit | null>(null)
  const interrupted = useRef<{edit: BriefEdit; before: ReviewBrief} | null>(null)
  const keys = useRef(new Map<string, string>())
  const active = useRef<AbortController | null>(null)
  const running = useRef<Promise<boolean> | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const problem = useRef<Problem | null>(null)
  const action = useRef<BriefAction | null>(null)
  const [actionError, setActionError] = useState('')
  const [, render] = useState(0)
  const update = () => render(n => n + 1)

  useLayoutEffect(() => {
    const controller = new AbortController()
    active.current = controller
    return () => {
      controller.abort()
      clearTimeout(timer.current)
    }
  }, [])

  const dirty = queue.current.length > 0
  useEffect(() => {
    if (!dirty) return
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  function accept(saved: ReviewBrief, edit: BriefEdit) {
    current.current = saved
    queue.current = queue.current.filter(item => item !== edit)
    if (edit.kind !== 'section') return
    const stored = sectionBlocks(saved, edit.section)
    const assigned = new Map(edit.blocks.map((block, index) => [block.block_id, stored[index].block_id]))
    for (const [old, id] of assigned) if (localBlock(old)) keys.current.set(id, old)
    queue.current = queue.current.map(item => item.kind === 'section' && item.section === edit.section
      ? {...item, blocks: item.blocks.map(block => ({...block, block_id: assigned.get(block.block_id) ?? block.block_id}))}
      : item)
  }

  function lose(status: 'denied' | 'lost') {
    problem.current = status
    queue.current = []
    interrupted.current = null
    if (status === 'denied') onDenied()
  }

  async function reconcile(signal: AbortSignal) {
    const attempt = interrupted.current
    if (!attempt) return
    try {
      const saved = await readBrief(target, signal)
      if (signal.aborted) return
      interrupted.current = null
      current.current = saved
      if (confirms(attempt.before, saved, attempt.edit)) {
        accept(saved, attempt.edit)
        const expected = project(attempt.before, attempt.edit)
        problem.current = queue.current.some(edit => saved.state !== 'draft' ||
          (slot(edit) !== slot(attempt.edit) && changed(expected, saved, edit))) ? 'conflict' : null
      } else {
        // Keep the latest local value for this target, including input during the write.
        problem.current = changed(attempt.before, saved, attempt.edit) ? 'conflict' : 'failed'
        queue.current = queue.current.filter((item, i, all) => item !== attempt.edit ||
          !all.slice(i + 1).some(next => slot(item) === slot(next)))
      }
    } catch (error) {
      if (signal.aborted) return
      const code = error instanceof ApiError ? error.status : 0
      if (code === 401 || code === 403) lose('denied')
      else if (code === 404 || code === 410) lose('lost')
      else problem.current = 'failed'
    }
  }

  function flush(retry = false): Promise<boolean> {
    if (running.current) return running.current
    clearTimeout(timer.current)
    const signal = active.current?.signal
    if (!signal || signal.aborted) return Promise.resolve(false)
    if (problem.current && !retry) return Promise.resolve(false)
    const recovering = !!interrupted.current
    const process = async () => {
      if (recovering) {
        await reconcile(signal)
        if (problem.current || signal.aborted) return false
      } else if (retry) {
        problem.current = null
      }
      while (queue.current.length && !signal.aborted) {
        const edit = queue.current[0]
        const before = current.current
        if (!valid(before, edit)) {
          problem.current = 'conflict'
          return false
        }
        sent.current = edit
        try {
          const saved = checked(await write(target, signal, edit), target)
          if (signal.aborted) return false
          if (!confirms(before, saved, edit)) throw new ApiError(503, 'unconfirmed', 'Save unconfirmed.')
          accept(saved, edit)
        } catch (error) {
          if (signal.aborted) return false
          const code = error instanceof ApiError ? error.status : 0
          if (code === 401 || code === 403) lose('denied')
          else {
            interrupted.current = {edit, before}
            await reconcile(signal)
          }
          if (problem.current) return false
        } finally {
          sent.current = null
          if (!signal.aborted) update()
        }
        // Let newer typing receive its own quiet period after this write.
        if (timer.current !== undefined && !retry) return false
      }
      return !signal.aborted
    }
    timer.current = undefined
    // A microtask lets running be set before even a synchronous validation failure.
    running.current = Promise.resolve().then(process).finally(() => {
      running.current = null
      if (!signal.aborted) update()
    })
    update()
    return running.current
  }

  function change(edit: BriefEdit, immediate = false) {
    if (action.current) return
    const protectedEdit = sent.current ?? interrupted.current?.edit
    queue.current = queue.current.filter(item => item === protectedEdit || slot(item) !== slot(edit))
    queue.current.push(edit)
    clearTimeout(timer.current)
    timer.current = undefined
    update()
    if (problem.current) return
    if (immediate) void flush()
    else timer.current = setTimeout(() => {
      timer.current = undefined
      void flush()
    }, quietPeriodMs)
  }

  async function finish() {
    clearTimeout(timer.current)
    timer.current = undefined
    if (running.current) await running.current
    if (queue.current.length && !problem.current) await flush()
    return !queue.current.length
  }

  function discard() {
    queue.current = []
    problem.current = null
    update()
  }

  async function perform(next: BriefAction) {
    const signal = active.current?.signal
    if (!signal || signal.aborted || action.current || problem.current) return
    action.current = next
    setActionError('')
    update()
    try {
      if (next === 'approval' || next === 'reopen') {
        if (!await finish() || problem.current || signal.aborted) return
        const nextState = next === 'approval' ? 'approved' : 'draft'
        if (current.current.state === nextState) return
        try {
          const saved = checked(await briefRequest<ReviewBrief>(target, signal, '/' + next, 'POST'), target)
          if (saved.state !== nextState) {
            throw new ApiError(503, 'unconfirmed', 'Brief update unconfirmed.')
          }
          if (!signal.aborted) current.current = saved
        } catch (error) {
          const status = error instanceof ApiError ? error.status : 0
          if (signal.aborted || status === 401 || status === 403 || status === 404 || status === 410) throw error
          const saved = await readBrief(target, signal)
          if (signal.aborted) return
          current.current = saved
          if (saved.state === nextState) return
          throw error
        }
      } else {
        if (current.current.state !== 'approved') return
        const {blob, filename} = await briefRequest(target, signal, '/download/' + next, 'GET', undefined,
          async response => {
            const disposition = response.headers.get('Content-Disposition') ?? ''
            const encoded = disposition.match(/; filename\*=UTF-8''([^;]+)/i)?.[1]
            const filename = encoded ? decodeURIComponent(encoded) : disposition.match(/; filename="([^"]+)"/i)?.[1]
            return {blob: await response.blob(), filename}
          })
        if (signal.aborted) return
        if (blob.type !== contentTypes[next] || !blob.size || !filename) throw new Error('Invalid export file.')
        const url = URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = url
        link.download = filename
        try {
          document.body.append(link)
          link.click()
        } finally {
          link.remove()
          setTimeout(URL.revokeObjectURL.bind(URL, url), 1000)
        }
      }
    } catch (error) {
      if (signal.aborted) return
      const status = error instanceof ApiError ? error.status : 0
      if (status === 401 || status === 403) lose('denied')
      else if (status === 404 || status === 410) lose('lost')
      else {
        setActionError(error instanceof ApiError ? error.message : 'Could not download the brief. Retry the download.')
        if ((next === 'pdf' || next === 'docx') && status === 409) {
          try {
            const saved = await readBrief(target, signal)
            if (!signal.aborted) current.current = saved
          } catch (readError) {
            if (signal.aborted) return
            const readStatus = readError instanceof ApiError ? readError.status : 0
            if (readStatus === 401 || readStatus === 403) lose('denied')
            else if (readStatus === 404 || readStatus === 410) lose('lost')
          }
        }
      }
    } finally {
      action.current = null
      if (!signal.aborted) update()
    }
  }

  return {
    brief: queue.current.reduce(project, current.current), saved: current.current, dirty,
    saving: !!running.current, problem: problem.current, needsRead: !!interrupted.current,
    pending: queue.current, canReapply: !!queue.current[0] && valid(current.current, queue.current[0]),
    change, finish, retry: () => flush(true), discard, blockKey: (id: string) => keys.current.get(id) ?? id,
    performing: action.current, actionError, perform,
    confirmed: () => problem.current || queue.current.length ? null : current.current,
  }
}
