import {element as el,button,input,select,providers,utcDay,runLabel} from './types'
import type {Batch,Provider,Mode} from './types'
import type {Sequence} from './timeline'
import {icon} from './icons'

export function playState(playing:boolean){
  button('play').innerHTML=icon(playing?'pause':'play')
  button('play').ariaLabel=playing?'暂停':'播放'
}
export function options(id:string,items:[string,string][],preferred?:string){
  const box=select(id)
  box.replaceChildren(...items.map(([value,label])=>new Option(label,value)))
  if(preferred&&items.some(([v])=>v===preferred))box.value=preferred
  return box.value
}
export function providerButtons(batches:Batch[],selected:Provider|undefined,mode:Mode,change:(provider:Provider)=>void){
  el('sources').hidden=el('forecast').hidden=mode==='source'
  if(!selected)return
  document.body.style.setProperty('--tone','var(--'+selected+')')
  const buttons=(Object.keys(providers) as Provider[]).filter(p=>batches.some(b=>b.provider===p)).map(p=>{
    const btn=document.createElement('button')
    btn.style.setProperty('--provider','var(--'+p+')')
    btn.ariaPressed=String(selected===p)
    if(p==='model'){btn.className='ai';btn.innerHTML='<b>AI</b> 模型'}
    else btn.textContent=providers[p]
    btn.title=p==='copernicus'?'Copernicus 官方预报':p==='model'?'AI 模型预测':'本地算法预测'
    btn.onclick=()=>change(p)
    return btn
  })
  el('provider').replaceChildren(...buttons)
}
const pos=(i:number,n:number)=>100*i/Math.max(1,n-1)+'%'
const track=()=>el('track')
export function labels({times,split}:Sequence,index:number){
  const n=times.length
  const stride=Math.max(1,Math.ceil((n-1)*parseFloat(getComputedStyle(track()).fontSize)*3.8/Math.max(1,track().clientWidth)))
  const marks:HTMLElement[]=[]
  for(let i=0;i<n;i+=stride){
    if(n-1-i<stride&&i!==n-1&&i!==0)break
    marks.push(mark(i))
  }
  if(n>1&&(n-1)%stride)marks.push(mark(n-1))
  function mark(i:number){
    const tick=document.createElement('span')
    tick.dataset.index=String(i)
    tick.textContent=times[i].slice(5,10).replace('-','/')
    tick.style.left=pos(i,n)
    tick.classList.toggle('selected',i===index)
    return tick
  }
  el('marks').replaceChildren(...marks)
  el('ruler').style.backgroundSize=100/Math.max(1,n-1)*stride/4+'% 100%'
  // A historical boundary must not be called "today".
  const today=times.findIndex(t=>t.slice(0,10)===utcDay())
  el('today').hidden=today<0
  el('today').style.left=pos(today,n)
  track().style.setProperty('--split',split===n?'100%':pos(Math.max(0,split-1),n))
}
export function buildDock(seq:Sequence,index:number,wanted?:string){
  const {times,split}=seq
  options('date',times.map((t,i)=>[t,t.slice(0,19).replace('T',' ')+' · '+(i<split?'源场':'预报')]),times[index])
  if(index<0&&wanted){
    const missing=new Option(wanted.slice(0,16)+' · 缺测',wanted,false,true)
    missing.disabled=true;select('date').add(missing)
    el('dateText').textContent=wanted.slice(0,10)
    el('kind').textContent='缺测'
  }
  const range=input('timeline')
  range.max=String(Math.max(0,times.length-1))
  range.disabled=button('play').disabled=times.length<2
  range.value=String(Math.max(index,0))
  labels(seq,index)
}
export function setTime(seq:Sequence,i:number,weight:number){
  const {times,split,batch}=seq
  const t=Date.parse(times[i]),time=new Date(weight?t+(Date.parse(times[i+1])-t)*weight:t).toISOString()
  const forecast=i>=split
  const name=weight?(i+1===split?'源场 → 预报':'时间插值'):forecast?'预报':'源场'
  const range=input('timeline')
  select('date').value=times[i];range.value=String(i)
  button('prev').disabled=i<=0
  button('next').disabled=i>=times.length-1
  range.setAttribute('aria-valuetext',time.slice(0,16).replace('T',' ')+' UTC · '+name)
  el('dateText').textContent=time.slice(0,10)
  el('clock').textContent=time.slice(11,16)+' UTC'
  el('kind').textContent=name
  el('kind').classList.toggle('forecast',forecast)
  el('kind').title=forecast&&batch?runLabel(batch)+' · '+batch.batch_date+' 批次':''
  track().style.setProperty('--pos',pos(i+weight,times.length))
  const active=el('marks').querySelector<HTMLElement>('.selected')
  if(active?.dataset.index!==String(i)){
    active?.classList.remove('selected')
    el('marks').querySelector('[data-index="'+i+'"]')?.classList.add('selected')
  }
}
