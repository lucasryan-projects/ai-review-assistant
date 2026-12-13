import { useState } from 'react'
import type { RecordItem } from './ManagerRecords'
import { documentText, fieldLabel } from './employeeDocumentModel'
import './RecordExplorer.css'

const categoryLabels: Record<string,string> = {goals:'Goals',tasks:'Tasks',training:'Training',reviews:'Performance Reviews',self_assessments:'Self-Assessments'}
const icons: Record<string,string> = {goals:'◎',tasks:'☑',training:'▣',reviews:'▤',self_assessments:'✎'}
// Use the API's source date: goal start, task creation, training assignment,
// self-assessment submission. Reviews have no timestamp; never infer one from a period.
export function recordDate(record:RecordItem):string|null {
  const date=record.date?.slice(0,10)
  if(!date || !/^\d{4}-\d{2}-\d{2}$/.test(date))return null
  const parsed=new Date(`${date}T00:00:00Z`)
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0,10)===date ? date : null
}
export function RecordExplorer({records,counts,selectedId,onOpen,initialCategory='all'}:{initialCategory?:string;records:RecordItem[];counts?:Record<string,number>;selectedId?:string;onOpen:(record:RecordItem,button:HTMLButtonElement)=>void}) {
  const [category,setCategory]=useState(initialCategory),[search,setSearch]=useState(''),[sort,setSort]=useState('recent'),[status,setStatus]=useState('all')
  const categories=Array.from(new Set([...Object.keys(categoryLabels),...Object.keys(counts??{}),...records.map(r=>r.category)]))
  const count=(c:string)=>counts?.[c]??records.filter(r=>r.category===c).length
  const total=categories.reduce((sum,c)=>sum+count(c),0)
  const inCategory=records.filter(r=>category==='all'||r.category===category)
  const statuses=Array.from(new Set(inCategory.flatMap(r=>r.status?[r.status]:[]))).sort()
  const query=search.trim().toLocaleLowerCase()
  const visible=inCategory.filter(r=>(status==='all'||r.status===status)&&[r.title,categoryLabels[r.category]??fieldLabel(r.category),r.status,...Object.entries(r.fields).filter(([k])=>!/(^id$|_ids?$)/.test(k)).map(([,v])=>v)].filter(v=>v!=null).join(' ').toLocaleLowerCase().includes(query)).sort((a,b)=>{
    const title=a.title.localeCompare(b.title,undefined,{sensitivity:'base'})
    if(sort==='title')return title||a.record_id.localeCompare(b.record_id)
    const da=recordDate(a),db=recordDate(b)
    if(!da||!db)return da?-1:db?1:title||a.record_id.localeCompare(b.record_id)
    return (sort==='oldest'?da.localeCompare(db):db.localeCompare(da))||title||a.record_id.localeCompare(b.record_id)
  })
  return <div className="record-explorer">
    <div className="record-filters" role="group" aria-label="Record categories">
      {['all',...categories].map(c=><button type="button" key={c} autoFocus={initialCategory !== 'all' && c === initialCategory} aria-pressed={category===c} onClick={()=>{setCategory(c);setStatus('all')}}>{c==='all'?'All Records':categoryLabels[c]??fieldLabel(c)} <span>{c==='all'?total:count(c)}</span></button>)}
    </div>
    <div className="record-controls"><label>Search records<input type="search" placeholder="Search titles, descriptions, metadata…" value={search} onChange={e=>setSearch(e.target.value)}/></label><label>Sort by<select value={sort} onChange={e=>setSort(e.target.value)}><option value="recent">Most recent first</option><option value="oldest">Oldest first</option><option value="title">Title (A–Z)</option></select></label>{statuses.length>0&&<label>Status<select value={status} onChange={e=>setStatus(e.target.value)}><option value="all">All statuses</option>{statuses.map(s=><option key={s}>{s}</option>)}</select></label>}</div>
    <p className="record-result-count" role="status">{visible.length} of {records.length} loaded records</p>
    <div className="record-columns" aria-hidden="true"><span>Record</span><span>Category</span><span>Source date</span><span>Status</span><span/></div>
    <ul className="record-rows" aria-label="Employee records">{visible.map(r=><li key={r.record_id}><button type="button" className="record-row" data-record-id={r.record_id} aria-pressed={selectedId===r.record_id} onClick={e=>onOpen(r,e.currentTarget)}><span className="record-title"><span className="record-icon" aria-hidden="true">{icons[r.category]??'▤'}</span><strong>{documentText(r.title)}</strong></span><span className="record-category">{categoryLabels[r.category]??fieldLabel(r.category)}</span><span className="record-date">{recordDate(r)??'Date not recorded'}</span><span>{r.status&&<span className="record-status">{r.status}</span>}</span><span aria-hidden="true">↗</span></button></li>)}</ul>
    {!visible.length&&<div className="record-empty"><h4>{records.length?'No matching records':'No records available'}</h4><p>{records.length?'Try another search, category or status.':'There are no accessible records in this employee’s record bundle.'}</p>{records.length>0&&<button className="secondary" onClick={()=>{setSearch('');setCategory('all');setStatus('all')}}>Clear filters</button>}</div>}
  </div>
}
