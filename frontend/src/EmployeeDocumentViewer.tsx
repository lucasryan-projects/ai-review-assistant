import { useEffect, useRef, useState } from 'react'
import type { Employee } from './api/demo'
import { ApiError, demoRequest } from './api/demo'
import type { RecordItem } from './ManagerRecords'
import { safeDocument } from './employeeDocumentModel'
import type { EmployeeDocument } from './employeeDocumentModel'
import { renderDocument } from './employeeDocumentRenderer'
import type { DocumentPages, PageText } from './employeeDocumentRenderer'
import { theme } from '../config/theme'
import './EmployeeDocumentViewer.css'
import { RecordExplorer } from './RecordExplorer'

interface Bundle {employee:Employee; records:RecordItem[]}
function Page({lines}:{lines:PageText[]}) {
  return <svg className="document-page" viewBox="0 0 612 792" role="img" aria-label="Generated document page">
    <rect width="612" height="792" fill="white"/>
    <circle cx="62" cy="45" r="12.6" fill={theme.color.primary}/><circle cx="62" cy="55.5" r="12.6" fill={theme.color.sky}/>
    <path d="M48 84H564 M48 716H564" stroke={theme.color.border}/>
    {lines.map((line,i)=><text key={i} x={line.x} y={line.y} fontSize={line.size} fill={line.color} fontFamily={line.font==='display'?theme.font.display:theme.font.family} fontWeight={line.font==='display'?theme.font.heading:line.font==='semibold'?theme.font.semibold:theme.font.regular} xmlSpace="preserve">{line.text}</text>)}
  </svg>
}
function TextDocument({model,failed=false}:{model:EmployeeDocument;failed?:boolean}) {
  return <article className="document-text">{failed&&<p role="status">Page rendering unavailable. All document details remain readable below.</p>}<h4>{model.title}</h4><p>{model.employee}</p>{model.sections.map((s,i)=><section key={i}><h4>{s.title}</h4><dl>{s.fields.map(([k,v],j)=><div key={j}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></section>)}</article>
}
// Exported URLs remain valid while their isolated PDF tabs are open, including
// after persona changes. Closing a tab releases its URL; reload releases all.
function retainExport(url:string,tab:Window) {
  const timer=window.setInterval(()=>{if(tab.closed){URL.revokeObjectURL(url);window.clearInterval(timer)}},1500)
}
export function EmployeeDocuments({records,counts,employee,actorId,subjectId,initialRecordId,initialCategory}:{initialRecordId?:string;initialCategory?:string;records:RecordItem[];counts?:Record<string,number>;employee:Employee;actorId:number;subjectId:number}) {
  const [selected,setSelected]=useState<RecordItem|null>(null),[model,setModel]=useState<EmployeeDocument|null>(null),[rendered,setRendered]=useState<DocumentPages|null>(null)
  const [page,setPage]=useState(0),[error,setError]=useState(''),[pdfError,setPdfError]=useState(''),[busy,setBusy]=useState(false),[exporting,setExporting]=useState(false),[textView,setTextView]=useState(false)
  const workspace=useRef<HTMLDivElement>(null)
  const dialog=useRef<HTMLElement>(null),invoker=useRef<HTMLButtonElement|null>(null),request=useRef<AbortController|null>(null),exportRequest=useRef<AbortController|null>(null),pendingTab=useRef<Window|null>(null)
  // The parent bundle is already authorized. Reuse it for browsing; only explicit
  // retries and PDF exports need another scope check against the server.
  useEffect(()=>()=>{request.current?.abort();exportRequest.current?.abort();pendingTab.current?.close()},[])
  function close() {
    request.current?.abort();exportRequest.current?.abort();pendingTab.current?.close();pendingTab.current=null
    setSelected(null);setModel(null);setRendered(null);setPage(0);setError('');setPdfError('');setExporting(false)
    invoker.current?.focus()
  }
  useEffect(()=>{
    if(!selected){invoker.current?.focus();return}
    dialog.current?.focus()
    function escape(event:KeyboardEvent){if(event.key==='Escape'){event.preventDefault();close()}}
    document.addEventListener('keydown',escape)
    return ()=>document.removeEventListener('keydown',escape)
  },[selected])
  async function retrieve(record:RecordItem,signal:AbortSignal) {
    const bundle=await demoRequest<Bundle>(`/manager/reports/${subjectId}/record`,actorId,signal)
    const fresh=bundle.records.find(r=>r.record_id===record.record_id)
    if(!fresh)throw new ApiError(404,'unavailable','This record is no longer available in the permitted record sample.')
    return safeDocument(fresh,bundle.employee)
  }
  async function load(record:RecordItem,refresh=false) {
    exportRequest.current?.abort();pendingTab.current?.close();pendingTab.current=null;setExporting(false)
    request.current?.abort();const c=new AbortController();request.current=c
    setModel(null);setRendered(null);setPage(0);setError('');setPdfError('');setBusy(true);setTextView(false)
    try {
      const current=refresh?await retrieve(record,c.signal):safeDocument(record,employee)
      if(c.signal.aborted)return
      setModel(current)
      try {const result=await renderDocument(current,c.signal);if(!c.signal.aborted)setRendered(result)} catch { /* final readable field view */ }
    } catch(e) {if(!c.signal.aborted)setError(e instanceof Error?e.message:'Record unavailable.')}
    finally {if(!c.signal.aborted)setBusy(false)}
  }
  useEffect(()=>{
    if(!initialRecordId)return
    const record=records.find(r=>r.record_id===initialRecordId)
    if(record){
      invoker.current=Array.from(workspace.current?.querySelectorAll<HTMLButtonElement>('button[data-record-id]')??[]).find(button=>button.dataset.recordId===record.record_id)??null
      setSelected(record);void load(record)
    }
    else setError('The linked record is outside the loaded document sample. Browse the available records below.')
  },[initialRecordId,records])
  async function openPdf() {
    if(!selected || exporting)return
    setPdfError('')
    const tab=window.open('about:blank','_blank')
    if(!tab){setPdfError('PDF tab was blocked. Allow popups for this application and retry.');return}
    tab.opener=null;pendingTab.current=tab
    const c=new AbortController();exportRequest.current=c;setExporting(true)
    try {
      const current=await retrieve(selected,c.signal)
      if(c.signal.aborted)return
      const result=await renderDocument(current,c.signal)
      if(c.signal.aborted)return
      setModel(current);setRendered(result);setPage(0)
      const blob=result.pdf()
      if(blob.type!=='application/pdf'||blob.size===0)throw new Error('PDF generation failed.')
      if(tab.closed)throw new Error('The PDF tab was closed. Retry to open it again.')
      const url=URL.createObjectURL(blob)
      try {tab.location.replace(url);retainExport(url,tab)} catch(e){URL.revokeObjectURL(url);throw e}
      pendingTab.current=null
    } catch(e) {
      tab.close();pendingTab.current=null
      if(!c.signal.aborted){
        if(e instanceof ApiError){setModel(null);setRendered(null);setError(e.message)}
        setPdfError('PDF opening failed. '+(e instanceof Error?e.message:'Retry to try again.'))
      }
    } finally {if(!c.signal.aborted)setExporting(false)}
  }
  return <div ref={workspace} className={`record-workspace ${selected?'has-document':''}`}>
    {initialRecordId&&!selected&&error&&<p role="status">{error}</p>}
    <RecordExplorer initialCategory={initialCategory} records={records} counts={counts} selectedId={selected?.record_id} onOpen={(r,button)=>{invoker.current=button;setSelected(r);void load(r)}}/>
    {selected&&<aside ref={dialog} tabIndex={-1} role="dialog" className="document-drawer" aria-modal="false" aria-labelledby="employee-document-title">
      <div className="document-toolbar"><h3 id="employee-document-title">{selected.title}</h3><div className="document-actions"><button type="button" disabled={!model||busy||exporting} onClick={()=>void openPdf()}>{exporting?'Generating PDF…':'Open PDF in new tab'}</button><button type="button" className="secondary" onClick={close}>Close document</button></div></div>
      <div className="document-content">
        {busy&&<p role="status">Loading authorized document…</p>}
        {error&&<div role="alert">{error} <button onClick={()=>selected&&void load(selected,true)}>Retry document</button></div>}
        {pdfError&&<p role="alert">{pdfError} <button onClick={()=>void openPdf()}>Retry PDF</button></p>}
        {rendered&&<button className="secondary" onClick={()=>setTextView(v=>!v)}>{textView?'Show pages':'Read text version'}</button>}
        {rendered&&!textView&&<><nav className="document-actions" aria-label="Document pages"><button disabled={page===0} onClick={()=>setPage(p=>p-1)}>Previous page</button><p role="status">Page {page+1} of {rendered.pages.length}</p><button disabled={page===rendered.pages.length-1} onClick={()=>setPage(p=>p+1)}>Next page</button></nav><Page lines={rendered.pages[page]}/></>}
        {!busy&&model&&(!rendered||textView)&&<TextDocument model={model} failed={!rendered}/>}
      </div>
    </aside>}
  </div>
}
