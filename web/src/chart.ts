import {element as el, runLabel, unitLabel, utcDay} from './types'
import type {Series} from './types'

type Value=number|null
type Line={name:string; title:string; color:string; values:Value[]; key:string; model?:boolean}
const hidden=new Set<string>()
export const fmt=(v:Value)=>v===null||!Number.isFinite(v)?'—':v.toFixed(2).replace(/^-0\.00$/,'0.00')
let observer:ResizeObserver|undefined
export function stopChart(){observer?.disconnect()}

export function drawChart(data:Series){
  const svg=document.querySelector<SVGSVGElement>('#plot')!
  const keys=el('keys'),tip=el('tooltip')
  const {history,baseline,forecast}=data
  const dates=[...history.dates,baseline.date,...forecast.dates],base=history.dates.length
  const unit=unitLabel(data.units??'')
  el('chartUnits').textContent=unit
  const lines:Line[]=[{
    name:'历史源场',title:'历史源场',key:'source',color:'var(--source)',
    values:[...history.values,baseline.value,...forecast.dates.map(()=>null)]
  }]
  // Each run owns its own array. Only the observed baseline is shared.
  for(const run of forecast.series){
    const name=run.provider==='copernicus'?'Copernicus':runLabel(run)
    lines.push({key:run.provider+'/'+run.method,name,
      title:runLabel(run)+' · '+run.batch_date+' 批次'+(run.run_time?' · '+run.run_time:''),
      color:'var(--'+run.provider+')',model:run.provider==='model',
      values:[...history.dates.map(()=>null),baseline.value,...run.values]})
  }
  svg.replaceChildren();keys.replaceChildren();tip.hidden=true
  const table=el<HTMLTableElement>('dayTable')
  table.replaceChildren()
  const head=table.createTHead().insertRow()
  for(const name of ['日期 UTC',...lines.map(line=>line.name)]){
    const th=document.createElement('th');th.textContent=name;head.append(th)
  }
  const body=table.createTBody()
  dates.forEach((date,i)=>{
    const row=body.insertRow()
    if(i===base)row.className='baseDay'
    row.insertCell().textContent=date
    for(const line of lines)row.insertCell().textContent=fmt(i===base&&line.key!=='source'?null:line.values[i])
  })
  const w=svg.clientWidth,h=svg.clientHeight,left=49,right=w-22,top=30,bottom=h-32
  stopChart()
  observer=new ResizeObserver(()=>{
    if(svg.clientWidth&&(svg.clientWidth!==w||svg.clientHeight!==h))drawChart(data)
  })
  observer.observe(svg)
  svg.setAttribute('viewBox','0 0 '+w+' '+h)
  const x=(i:number)=>left+(right-left)*i/(dates.length-1)
  const numbers=lines.flatMap(l=>l.values).filter((v):v is number=>v!==null&&Number.isFinite(v))
  const low=numbers.length?Math.min(...numbers):0,high=numbers.length?Math.max(...numbers):1
  const pad=Math.max(.025,(high-low)*.11),min=low-pad,max=high+pad
  const y=(v:number)=>bottom-(bottom-top)*(v-min)/(max-min)
  const shape=(type:string,attrs:Record<string,string|number>,parent:SVGElement=svg,text?:string)=>{
    const node=document.createElementNS('http://www.w3.org/2000/svg',type)
    for(const [name,value] of Object.entries(attrs))node.setAttribute(name,String(value))
    if(text!==undefined)node.textContent=text
    parent.append(node);return node
  }
  const label=(x:number,y:number,text:string,anchor='middle',color='var(--text-2)')=>
    shape('text',{x,y,'text-anchor':anchor,fill:color,stroke:'none'},svg,text)
  shape('rect',{x:x(base),y:top,width:right-x(base),height:bottom-top,fill:'#38bdf80c',stroke:'none'})
  for(let i=0;i<=4;i++){
    const v=min+(max-min)*i/4
    shape('line',{x1:left,x2:right,y1:y(v),y2:y(v),stroke:'var(--line)','stroke-width':1})
    if(numbers.length)label(left-7,y(v)+5,fmt(v),'end')
  }
  for(const i of [0,3,base,base+4,dates.length-1])
    label(x(i),h-8,dates[i].slice(5).replace('-','/'),'middle',i===base?'var(--accent)':'var(--text-2)')
  shape('line',{x1:x(base),x2:x(base),y1:top-6,y2:bottom,stroke:'var(--accent)','stroke-width':1,'stroke-dasharray':'4 4'})
  label(x(base),16,baseline.date===utcDay()?'今天':'基准日','middle','var(--accent)')
  label(right-5,16,'预报','end')
  const guide=shape('g',{})
  const dismiss=()=>{guide.replaceChildren();tip.hidden=true}
  for(const line of lines){
    const group=shape('g',{stroke:line.color,'stroke-width':line.model?2.5:2,fill:'none'})
    if(line.model)group.classList.add('aiCurve')
    let path='',connected=false
    line.values.forEach((v,i)=>{
      if(v===null||!Number.isFinite(v)){connected=false;return}
      path+=(connected?'L':'M')+x(i)+','+y(v)
      connected=true
      if(i!==base)shape('circle',{cx:x(i),cy:y(v),r:line.model?2.9:2.45,fill:line.color,stroke:'none'},group)
    })
    shape('path',{d:path},group)
    const key=document.createElement('button')
    key.textContent=line.name;key.title=line.title;key.style.setProperty('--curve',line.color)
    const sync=()=>{
      const on=!hidden.has(line.key)
      group.style.display=on?'':'none';key.ariaPressed=String(on)
    }
    key.onclick=()=>{if(hidden.has(line.key))hidden.delete(line.key);else hidden.add(line.key);sync();dismiss()}
    sync();keys.append(key)
  }
  if(baseline.value!==null)
    shape('circle',{cx:x(base),cy:y(baseline.value),r:4.5,fill:'var(--accent)',stroke:'#e6f4fa','stroke-width':2})
  if(!numbers.length)label((left+right)/2,h/2,'此格点暂无有效值')
  else if(!forecast.series.length)label((x(base)+right)/2,top+18,'暂无可用预报')
  svg.append(guide)
  let current=base
  function inspect(i:number){
    current=i;guide.replaceChildren()
    const px=x(i)
    shape('line',{x1:px,x2:px,y1:top-3,y2:bottom,stroke:'#d7effaaa','stroke-width':1},guide)
    const title=document.createElement('strong')
    title.textContent=dates[i]+'  ·  '+unit
    tip.replaceChildren(title)
    for(const line of lines){
      // A branch starts at the source observation. It is not a D+0 forecast.
      const val=i===base&&line.key!=='source'?null:line.values[i]
      if(!hidden.has(line.key)&&val!==null&&Number.isFinite(val)){
        shape('circle',{cx:px,cy:y(val),r:4,stroke:line.color,fill:'var(--abyss-900)','stroke-width':2},guide)
      }
      const row=document.createElement('div'),number=document.createElement('b')
      row.style.setProperty('--curve',line.color)
      number.textContent=fmt(val)
      row.append(line.name,number);tip.append(row)
    }
    tip.hidden=false
    const box=svg.getBoundingClientRect()
    const side=el('point').getBoundingClientRect().left-tip.offsetWidth-12
    const anchor=box.left+px/w*box.width
    const start=side>8?side:anchor+(px>w/2?-tip.offsetWidth-12:12)
    tip.style.left=Math.max(4,Math.min(innerWidth-tip.offsetWidth-4,start))+'px'
    tip.style.top=Math.max(4,Math.min(innerHeight-tip.offsetHeight-4,box.top+(box.height-tip.offsetHeight)/2))+'px'
  }
  svg.onpointermove=e=>{
    const rect=svg.getBoundingClientRect(),px=(e.clientX-rect.left)/rect.width*w
    inspect(Math.max(0,Math.min(dates.length-1,Math.round((px-left)/(right-left)*(dates.length-1)))))
  }
  svg.onpointerleave=dismiss;svg.onblur=dismiss
  el('point').onscroll=dismiss
  svg.onkeydown=e=>{
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
      e.preventDefault()
      inspect(Math.max(0,Math.min(dates.length-1,current+(e.key==='ArrowRight'?1:-1))))
    }
  }
}
