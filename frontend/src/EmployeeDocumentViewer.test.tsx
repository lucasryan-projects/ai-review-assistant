import { fireEvent,render,screen,waitFor } from '@testing-library/react'
import { describe,it,expect,vi } from 'vitest'
import { EmployeeDocuments } from './EmployeeDocumentViewer'
import { renderDocument } from './employeeDocumentRenderer'
vi.mock('./employeeDocumentRenderer',()=>({renderDocument:vi.fn()}))
const employee={employee_id:7,display_name:'Report 7',position_title:'Analyst',department_name:null,employment_status:'Active'}
const record={record_id:'project_tasks:1',category:'tasks',title:'Actual task',status:null,date:null,fields:{description:'Authorized narrative'}}
const body={employee,records:[record]}
const reply=(value:unknown,status=200)=>new Response(JSON.stringify(value),{status})
function setup(){
 vi.mocked(renderDocument).mockImplementation(async document=>({document,pages:[[{x:48,y:120,size:11,color:'#000',text:'Authorized page'}],[{x:48,y:120,size:11,color:'#000',text:'Continuation'}]],pdf:()=>new Blob(['%PDF-'],{type:'application/pdf'})}))
 vi.stubGlobal('fetch',vi.fn().mockImplementation(async()=>reply(body)))
 return render(<EmployeeDocuments records={[record]} employee={employee} actorId={60} subjectId={7}/> )
}
async function open(){fireEvent.click(screen.getByRole('button',{name:/Actual task/}));await screen.findByText('Page 1 of 2')}
describe('document interactions and export boundaries',()=>{
 it('opens a dashboard-linked canonical record and explains records outside the sample',async()=>{
  const view=setup()
  view.rerender(<EmployeeDocuments records={[record]} employee={employee} actorId={60} subjectId={7} initialRecordId={record.record_id}/>)
  expect(await screen.findByRole('dialog')).toHaveAccessibleName('Actual task')
  await screen.findByText('Page 1 of 2')
  expect(fetch).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button',{name:'Close document'}))
  expect(screen.getByRole('button',{name:/Actual task/})).toHaveFocus()
  view.rerender(<EmployeeDocuments records={[record]} employee={employee} actorId={60} subjectId={7} initialRecordId="project_tasks:999"/>)
  expect(await screen.findByText(/outside the loaded document sample/)).toBeVisible()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
 })
 it('navigates pages, closes and restores focus without modifying the dashboard URL',async()=>{
  setup();const entry=screen.getByRole('button',{name:/Actual task/});entry.focus();await open()
  fireEvent.click(screen.getByText('Next page'));expect(screen.getByText('Continuation')).toBeVisible()
  fireEvent.keyDown(document,{key:'Escape'});expect(entry).toHaveFocus()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
 })
 it('opens an isolated tab from the click, revalidates scope and exports a PDF blob',async()=>{
  setup();await open()
  const replace=vi.fn(),tab={opener:{},closed:false,close:vi.fn(),location:{replace}}
  vi.stubGlobal('open',vi.fn(()=>tab));vi.stubGlobal('URL',class extends URL {static createObjectURL=vi.fn(()=> 'blob:document');static revokeObjectURL=vi.fn()})
  fireEvent.click(screen.getByText('Open PDF in new tab'))
  expect(window.open).toHaveBeenCalledWith('about:blank','_blank')
  await waitFor(()=>expect(replace).toHaveBeenCalledWith('blob:document'))
  expect(tab.opener).toBe(null)
  expect(URL.createObjectURL).toHaveBeenCalledWith(expect.objectContaining({type:'application/pdf'}))
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(vi.mocked(fetch).mock.calls[0][1]).toMatchObject({cache:'no-store',headers:{'X-Demo-Employee-Id':'60'}})
  expect(URL.revokeObjectURL).not.toHaveBeenCalled()
  tab.closed=true
 })
 it('retains the integrated view on blocked popup and PDF failure, allowing retry',async()=>{
  setup();await open();vi.stubGlobal('open',vi.fn(()=>null))
  fireEvent.click(screen.getByText('Open PDF in new tab'));expect(await screen.findByRole('alert')).toHaveTextContent('blocked')
  const tab={opener:null,closed:false,close:vi.fn(),location:{replace:vi.fn()}}
  vi.stubGlobal('open',vi.fn(()=>tab));vi.mocked(renderDocument).mockRejectedValueOnce(Error('font unavailable'))
  fireEvent.click(screen.getByText('Retry PDF'));await waitFor(()=>expect(tab.close).toHaveBeenCalled())
  expect(screen.getByText('Authorized page')).toBeVisible()
  expect(screen.getByRole('alert')).toHaveTextContent('font unavailable')
 })
 it('does not substitute stale fields for deleted or denied records; retry rechecks',async()=>{
  setup();await open()
  vi.stubGlobal('open',vi.fn(()=>({opener:null,closed:false,close:vi.fn(),location:{replace:vi.fn()}})))
  vi.mocked(fetch).mockResolvedValueOnce(reply({...body,records:[]}))
  fireEvent.click(screen.getByText('Open PDF in new tab'))
  await waitFor(()=>expect(screen.getAllByRole('alert')[0]).toHaveTextContent('no longer available'))
  expect(screen.queryByText('Authorized page')).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('Retry document'));await screen.findByText('Page 1 of 2')
  vi.stubGlobal('open',vi.fn(()=>({opener:null,closed:false,close:vi.fn(),location:{replace:vi.fn()}})))
  vi.mocked(fetch).mockResolvedValueOnce(reply({detail:{message:'Unavailable'}},403))
  fireEvent.click(screen.getByText('Open PDF in new tab'))
  await waitFor(()=>expect(screen.queryByText('Authorized page')).not.toBeInTheDocument())
 })
 it('shows complete readable text after renderer failure',async()=>{
  setup();vi.mocked(renderDocument).mockRejectedValue(Error('renderer'))
  fireEvent.click(screen.getByRole('button',{name:/Actual task/}))
  expect(await screen.findByText('Authorized narrative')).toBeVisible()
  expect(screen.queryByText('project_tasks:1')).not.toBeInTheDocument()
  expect(screen.getByText('Description')).toBeVisible()
 })
 it('aborts and rejects late document results on employee replacement',async()=>{
  const view=setup();let finish!:(r:Awaited<ReturnType<typeof renderDocument>>)=>void
  vi.mocked(renderDocument).mockImplementationOnce(()=>new Promise(r=>{finish=r}))
  fireEvent.click(screen.getByRole('button',{name:/Actual task/}))
  const signal=vi.mocked(renderDocument).mock.calls[0][1]
  view.rerender(<EmployeeDocuments key="8" records={[]} employee={{...employee,employee_id:8}} actorId={60} subjectId={8}/> )
  expect(signal?.aborted).toBe(true);finish({document:vi.mocked(renderDocument).mock.calls[0][0],pages:[],pdf:()=>new Blob()})
  await waitFor(()=>expect(screen.queryByText('Authorized page')).not.toBeInTheDocument())
 })
 it('preserves browsing controls and reuses loaded records when the drawer closes',async()=>{
  setup()
  fireEvent.change(screen.getByLabelText('Search records'),{target:{value:'Authorized'}})
  fireEvent.change(screen.getByLabelText('Sort by'),{target:{value:'title'}})
  fireEvent.click(screen.getByRole('button',{name:'Tasks 1'}))
  const entry=screen.getByRole('button',{name:/Actual task/})
  fireEvent.click(entry);await screen.findByText('Page 1 of 2')
  expect(screen.getByRole('dialog')).toHaveFocus()
  fireEvent.click(screen.getByText('Close document'))
  expect(entry).toHaveFocus()
  expect(screen.getByLabelText('Search records')).toHaveValue('Authorized')
  expect(screen.getByLabelText('Sort by')).toHaveValue('title')
  expect(screen.getByRole('button',{name:'Tasks 1'})).toHaveAttribute('aria-pressed','true')
  fireEvent.click(entry);await screen.findByText('Page 1 of 2')
  expect(fetch).not.toHaveBeenCalled()
 })
})
