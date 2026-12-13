import {fireEvent,render,screen,within} from '@testing-library/react'
import {describe,it,expect,vi} from 'vitest'
import {RecordExplorer,recordDate} from './RecordExplorer'
import type {RecordItem} from './ManagerRecords'
const records:RecordItem[]=[
 {record_id:'employee_goals:1',category:'goals',title:'Zulu goal',status:null,date:'2026-01-01',fields:{goal_description:'Customer collaboration'}},
 {record_id:'project_tasks:2',category:'tasks',title:'Bravo task',status:'Complete',date:'2026-02-01',fields:{description:'Customer collaboration'}},
 {record_id:'employee_training:3',category:'training',title:'Alpha training',status:'Assigned',date:'2026-03-01',fields:{provider:'Academy'}},
 {record_id:'performance_reviews:4',category:'reviews',title:'Q3-2026',status:null,date:null,fields:{review_period:'Q3-2026'}},
 {record_id:'self_assessments:5',category:'self_assessments',title:'Reflection',status:null,date:'invalid',fields:{submission_date:null}},
]
const rows=()=>within(screen.getByRole('list',{name:'Employee records'})).queryAllByRole('button')
describe('record explorer',()=>{
 it('shows server category totals when the existing record bundle is capped',()=>{
  render(<RecordExplorer records={records} counts={{goals:1,tasks:220,training:1,reviews:1,self_assessments:1}} onOpen={()=>{}}/>)
  expect(screen.getByRole('button',{name:'Tasks 220'})).toBeVisible()
  expect(screen.getByRole('button',{name:'All Records 224'})).toBeVisible()
  expect(screen.getByRole('status')).toHaveTextContent('5 of 5 loaded records')
 })
 it('shows actual counts for all five categories and combines category, metadata search and status',()=>{
  const open=vi.fn();render(<RecordExplorer records={records} onOpen={open}/>)
  expect(screen.getByRole('button',{name:'All Records 5'})).toHaveAttribute('aria-pressed','true')
  for(const category of ['Goals','Tasks','Training','Performance Reviews','Self-Assessments'])expect(screen.getByRole('button',{name:`${category} 1`})).toBeVisible()
  fireEvent.change(screen.getByLabelText('Search records'),{target:{value:'customer'}});expect(rows()).toHaveLength(2)
  fireEvent.click(screen.getByRole('button',{name:'Tasks 1'}));expect(rows()).toHaveLength(1)
  fireEvent.change(screen.getByLabelText('Status'),{target:{value:'Complete'}})
  fireEvent.click(rows()[0]);expect(open.mock.calls[0][0].record_id).toBe('project_tasks:2')
  fireEvent.click(screen.getByRole('button',{name:'Performance Reviews 1'}));expect(screen.queryByLabelText('Status')).not.toBeInTheDocument();expect(screen.getByText('No matching records')).toBeVisible()
  fireEvent.click(screen.getByText('Clear filters'));expect(rows()).toHaveLength(5)
 })
 it('sorts by actual dates with undated last in both directions and by title',()=>{
  render(<RecordExplorer records={records} onOpen={()=>{}}/>)
  expect(rows()[0]).toHaveTextContent('Alpha training')
  fireEvent.change(screen.getByLabelText('Sort by'),{target:{value:'oldest'}});expect(rows()[0]).toHaveTextContent('Zulu goal');expect(rows()[4]).toHaveTextContent('Date not recorded')
  fireEvent.change(screen.getByLabelText('Sort by'),{target:{value:'title'}});expect(rows()[0]).toHaveTextContent('Alpha training');expect(rows()[4]).toHaveTextContent('Zulu goal')
  expect(recordDate({...records[0],date:'2026-02-30'})).toBeNull()
 })
 it('handles an empty employee and new categories without a fabricated status or date',()=>{
  const view=render(<RecordExplorer records={[]} onOpen={()=>{}}/>);expect(screen.getByText('No records available')).toBeVisible()
  view.rerender(<RecordExplorer records={[{...records[0],category:'other',date:null}]} onOpen={()=>{}}/>);expect(screen.getByRole('button',{name:'Other 1'})).toBeVisible();expect(rows()[0]).toHaveTextContent('Date not recorded')
 })
})
