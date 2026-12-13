import type { jsPDF as PdfDocument } from 'jspdf'
import { theme } from '../config/theme'
import type { EmployeeDocument } from './employeeDocumentModel'

export type DocumentFont = 'body' | 'semibold' | 'display'
export interface PageText { x: number; y: number; size: number; text: string; color: string; font?: DocumentFont }
export interface DocumentPages { pages: PageText[][]; document: EmployeeDocument; pdf: () => Blob }
const blue = theme.color.primary, muted = theme.color.textMuted
const fonts = {
  body: {file:'Inter.ttf',family:'Inter',style:'normal'},
  semibold: {file:'Inter-SemiBold.ttf',family:'Inter',style:'bold'},
  display: {file:'InterTight-SemiBold.ttf',family:'InterTight',style:'normal'},
} as const
const fontData = new Map<string,string>()
async function loadFont(file: string, signal: AbortSignal) {
  const cached = fontData.get(file)
  if (cached) return cached
  const response = await fetch(`${import.meta.env.BASE_URL}fonts/${file}`,{signal})
  if (!response.ok) throw new Error('Local document font unavailable.')
  const bytes = new Uint8Array(await response.arrayBuffer())
  let binary = ''
  for (let i=0;i<bytes.length;i+=8192) binary+=String.fromCharCode(...bytes.subarray(i,i+8192))
  const encoded=btoa(binary)
  fontData.set(file,encoded)
  return encoded
}

export async function warmDocumentResources(signal: AbortSignal) {
  await Promise.all([
    import('jspdf'),
    ...Object.values(fonts).map(font => loadFont(font.file, signal)),
  ])
}

/** Shared font faces, metrics and positions drive both SVG pages and actual PDF text. */
export async function renderDocument(model: EmployeeDocument, signal: AbortSignal): Promise<DocumentPages> {
  const loadedFonts = await Promise.all(Object.values(fonts).map(async font=>({...font,data:await loadFont(font.file,signal)})))
  if (signal.aborted) throw new DOMException('Cancelled','AbortError')
  const { jsPDF } = await import('jspdf')
  const pdf: PdfDocument = new jsPDF({unit:'pt',format:'letter',putOnlyUsedFonts:true})
  for (const font of loadedFonts) {pdf.addFileToVFS(font.file,font.data);pdf.addFont(font.file,font.family,font.style)}
  const selectFont = (face: DocumentFont) => pdf.setFont(fonts[face].family,fonts[face].style)
  const pages: PageText[][] = [[]]
  let y=122
  const add=(text:string,x:number,at:number,size=10.5,color: string=theme.color.text,font:DocumentFont='body')=>pages[pages.length-1].push({text,x,y:at,size,color,font})
  const next=()=>{pages.push([]);y=122}
  const wrap=(text:string,width:number,size:number,font:DocumentFont):string[]=>{
    selectFont(font);pdf.setFontSize(size)
    return String(text).split(/\r\n|\r|\n/).flatMap(line=>line ? pdf.splitTextToSize(line,width) as string[] : [''])
  }
  const paragraph=(text:string,size:number,color:string,gap=8,font:DocumentFont='body')=>{
    for (const line of wrap(text,516,size,font)) {if(y+size>700)next();add(line,48,y,size,color,font);y+=size*1.45}
    y+=gap
  }
  paragraph(model.title,24,theme.color.text,8,'display')
  paragraph(model.employee,11,theme.color.text)
  if(model.limitation)paragraph(model.limitation,10,muted)
  for(const section of model.sections){
    if(y>650)next()
    paragraph(section.title,12,blue,5,'display')
    for(const [label,value] of section.fields){
      if(value.length>180){
        if(section.fields.length>1)paragraph(label,9,muted,3,'semibold')
        paragraph(value,10.5,theme.color.text);continue
      }
      const labels=wrap(label,150,9,'semibold'), values=wrap(value,348,10.5,'body')
      const count=Math.max(labels.length,values.length)
      for(let i=0;i<count;i++){
        if(y+16>700){next();add(`${label} (continued)`,48,y,9,muted,'semibold');y+=16}
        if(labels[i])add(labels[i],48,y,9,muted,'semibold')
        if(values[i])add(values[i],216,y)
        y+=16
      }
      y+=8
    }
    y+=8
  }
  pages.forEach((page,index)=>{
    page.unshift({text:theme.brand.name,x:84,y:54,size:18,color:blue,font:'display'},
      {text:theme.brand.companyName,x:320,y:43,size:10,color:blue,font:'semibold'},
      {text:'GENERATED SYNTHETIC-RECORD DOCUMENT',x:320,y:60,size:7,color:muted,font:'body'})
    page.push({text:'Generated synthetic-record view; not an original uploaded file.',x:48,y:740,size:7.5,color:muted,font:'body'},
      {text:`${index+1} / ${pages.length}`,x:530,y:740,size:8,color:muted,font:'body'})
  })
  return {pages,document:model,pdf:()=>{
    pages.forEach((page,index)=>{
      if(index)pdf.addPage('letter')
      pdf.setFillColor(blue);pdf.circle(62,45,12.6,'F');pdf.setFillColor(theme.color.sky);pdf.circle(62,55.5,12.6,'F')
      pdf.setDrawColor(theme.color.border);pdf.line(48,84,564,84);pdf.line(48,716,564,716)
      for(const line of page){selectFont(line.font??'body');pdf.setFontSize(line.size);pdf.setTextColor(line.color);pdf.text(line.text,line.x,line.y)}
    })
    pdf.setProperties({title:model.title,author:theme.brand.companyName})
    return pdf.output('blob')
  }}
}
