import * as api from './api'
import type {Batch,Meta,Series} from './types'
import {button,element as el,unitLabel,styles,runLabel} from './types'
import {drawChart,fmt,stopChart} from './chart'
import {icon} from './icons'
import {toast} from './display'

const coord=(v:number,positive:string,negative:string)=>Math.abs(v).toFixed(2)+'°'+(v<0?negative:positive)
export const locationLabel=([x,y]:number[])=>coord(x,'E','W')+'  ·  '+coord(y,'N','S')
import {profileAt,plotProfile,downloadSeries,downloadProfile} from './profile'
let active:AbortController|undefined
let current:Parameters<typeof loadPoint>|undefined
let tab:'time'|'profile'='time'
const csv=button('csv')
function switchTab(next:typeof tab){
  if(tab===next||!current)return
  tab=next
  el('point').scrollTop=0
  void loadPoint(...current)
}
button('timeTab').onclick=()=>switchTab('time')
button('profileTab').onclick=()=>switchTab('profile')
let resize:ResizeObserver|undefined
export function clearPoint(){
  active?.abort();current=undefined;resize?.disconnect()
  stopChart()
  el('tooltip').hidden=true
  el('point').hidden=true
  el<HTMLDetailsElement>('errors').open=false
  el<HTMLDetailsElement>('daily').open=false
  el('point').scrollTop=0
}
export async function loadPoint(meta:Meta,depth:number,location:number[],batch?:Batch){
  active?.abort()
  resize?.disconnect()
  stopChart()
  current=[meta,depth,location,batch]
  csv.disabled=true;csv.onclick=null
  button('timeTab').ariaPressed=String(tab==='time')
  button('profileTab').ariaPressed=String(tab==='profile')
  el('profile').hidden=true
  const controller=active=new AbortController()
  const params=new URLSearchParams({dataset_id:meta.dataset_id,base_date:meta.forecast_id&&batch?batch.batch_date:meta.selected_time.slice(0,10),
    longitude:String(location[0]),latitude:String(location[1]),depth_m:String(depth)})
  if(batch)params.set('forecast_id',batch.forecast_id)
  el('point').hidden=false
  el('tooltip').hidden=true
  el('pointIcon').innerHTML=icon(meta.variable==='thetao'?'temp':'drop')
  el('pointTitle').textContent=styles[meta.variable]?.label??meta.variable
  el('pointBody').hidden=true
  el('pointInfo').textContent='正在查询选中格点…'
  try{
    if(tab==='profile'){
      const result=await profileAt(meta,location,controller.signal)
      if(controller.signal.aborted)return
      el('pointInfo').textContent=locationLabel(result.center)+' · 1×1 原生格 · '+result.values.length+' 层'
      el('profile').hidden=false
      plotProfile(result,depth)
      resize=new ResizeObserver(()=>plotProfile(result,depth))
      resize.observe(el('profilePlot'))
      csv.disabled=false;csv.onclick=()=>downloadProfile(result)
      return
    }
    const data=await api.point(params,controller.signal)
    if(controller.signal.aborted)return
    if(batch&&data.comparison&&(data.comparison.rows.length!==batch.times.length||
      data.comparison.rows.some(row=>row.version!==batch.versions[row.time])))throw Error('预报已更新，请刷新目录后重新比较')
    showPoint(data)
    csv.disabled=false;csv.onclick=()=>downloadSeries(data)
  }catch(e){
    if(!controller.signal.aborted){
      controller.abort()
      el('pointInfo').textContent='格点数据暂不可用'
      toast((e as Error).message)
    }
  }
}
function showPoint(data:Series){
  el('pointInfo').textContent=locationLabel(data.cell.center)+' · '+data.depth_m.toFixed(3)+' m'
  el('pointBody').hidden=false
  el('pointValue').textContent=fmt(data.baseline.value)
  el('pointUnit').textContent=unitLabel(data.units??'')
  el('pointDate').textContent=data.baseline.date
  drawChart(data)
  const c=data.comparison
  el('comparison').hidden=!c
  if(!c)return
  el('run').textContent=runLabel(c)+' · '+c.batch_date+' 批次'
  el('run').title=c.run_time?'起报时间 '+c.run_time:''
  el('pairCount').textContent=c.count?'有效配对 '+c.count+' 组':'暂无有效配对 · 0 组'
  for(const id of ['mae','rmse'] as const){
    const value=el(id)
    value.textContent=c.count?fmt(c[id]):'—'
    value.nextElementSibling!.textContent=unitLabel(c.units??data.units??'')
  }
  const rows=el<HTMLTableSectionElement>('rows')
  rows.replaceChildren()
  for(const row of c.rows){
    const tr=rows.insertRow()
    const t=tr.insertCell()
    t.textContent=row.time.slice(5,16).replace('T',' ')
    t.title=row.time+' · '+unitLabel(row.units)
    tr.insertCell().textContent=fmt(row.prediction)
    tr.insertCell().textContent=fmt(row.reference)
    const error=tr.insertCell()
    if(!row.available_at||!row.on_time){
      const badge=document.createElement('span')
      badge.textContent=row.available_at?'迟发':'缺层'
      error.append(badge)
    }else error.textContent=fmt(row.error)
  }
}
