import {demo,element as el,unitLabel,matchDepth} from './types'
import type {Meta,Series} from './types'
import {column,cell} from './map/raster'
import {binary} from './api'
import {demoProfile} from './demo/fields'
import {fmt} from './chart'

type Value=number|null
export type Profile={values:Value[];center:number[];meta:Meta}
const cache=new Map<string,Profile>()

// Unlike a time-series baseline, each level must be from the exact displayed
// valid time, including when the active map is a forecast.
export async function profileAt(m:Meta,location:number[],signal:AbortSignal):Promise<Profile>{
  const x=column(m,location[0]),y=cell(m.latitude_edges,location[1],false)
  if(x<0||y<0)throw Error('超出当前网格范围')
  const center=[(m.longitude_edges[x]+m.longitude_edges[x+1])/2,(m.latitude_edges[y]+m.latitude_edges[y+1])/2]
  const key=[m.dataset_id,m.forecast_id,m.version,m.selected_time,m.grid_id,x,y].join('/')
  const cached=cache.get(key)
  if(cached)return {...cached,meta:m}
  const values:Value[]=demo?demoProfile(center[0],center[1],m.selected_time,m.variable==='so',m.provider):[]
  if(!demo){
    const size=m.block_size,row=Math.floor(y/size),col=Math.floor(x/size)
    const w=Math.min(size,m.width-col*size),h=Math.min(size,m.height-row*size)
    let cursor=0
    async function worker(){
      while(cursor<m.depths_m.length){
        signal.throwIfAborted()
        const index=cursor++
        const params=new URLSearchParams({dataset_id:m.dataset_id,version:m.version,variable:m.variable,
          time:m.selected_time,depth_index:String(index),factor:'1',row:String(row),col:String(col)})
        if(m.forecast_id)params.set('forecast_id',m.forecast_id)
        const buffer=await binary('/field/block?'+params,signal)
        if(buffer.byteLength!==w*h*4)throw Error('剖面数值块长度错误')
        const value=new DataView(buffer).getFloat32(((y%size)*w+x%size)*4,true)
        values[index]=Number.isFinite(value)?value:null
      }
    }
    await Promise.all(Array.from({length:Math.min(m.depths_m.length,4)},worker))
  }
  signal.throwIfAborted()
  const result={values,center,meta:m}
  cache.set(key,result)
  if(cache.size>24)cache.delete(cache.keys().next().value!)
  return result
}

export function plotProfile({values,meta:m}:Profile,depth:number){
  const svg=el('profilePlot'),z=m.depths_m,unit=unitLabel(m.units)
  const valid=values.filter((v):v is number=>v!==null)
  const i=matchDepth(z,depth)
  el('profileTitle').textContent=(m.variable==='so'?'盐度':'位温')+' · '+unit
  el('profileDate').textContent=m.selected_time.slice(0,16).replace('T',' ')+' UTC'
  svg.replaceChildren()
  const note=el('profileNote')
  note.textContent=z.length===1?'当前数据集仅含单层深度':!valid.length?'该格点各层均缺测':'当前层'
  note.textContent+='  ·  '+depth.toFixed(2)+' m  /  '+fmt(values[i])+' '+unit
  svg.hidden=z.length<2||!valid.length
  if(svg.hidden)return
  const w=svg.clientWidth,h=svg.clientHeight,l=57,r=w-28,top=42,bottom=h-28
  const span=Math.max(.2,Math.max(...valid)-Math.min(...valid))
  const min=Math.min(...valid)-span*.12,max=Math.max(...valid)+span*.12
  const x=(v:number)=>l+(v-min)/(max-min)*(r-l)
  const dz=Math.max(1,...z),y=(v:number)=>top+v/dz*(bottom-top)
  const shape=(type:string,attrs:Record<string,string|number>,text?:string)=>{
    const e=document.createElementNS('http://www.w3.org/2000/svg',type)
    for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v))
    if(text)e.textContent=text
    svg.append(e)
    return e
  }
  const line=(x1:number,y1:number,x2:number,y2:number)=>shape('line',{x1,y1,x2,y2,stroke:'var(--line)','stroke-width':1})
  const label=(x:number,y:number,text:string,anchor='middle')=>shape('text',{x,y,'text-anchor':anchor,fill:'#b6c4db',stroke:'none'},text)
  label(0,21,'m ↓','start')
  for(let k=0;k<=4;k++){
    const v=min+(max-min)*k/4
    label(x(v),21,fmt(v))
    line(x(v),top,x(v),bottom)
  }
  const step=[1,2,5,10,20,50,100,200,250,500,1000,2000].find(a=>a>=dz/7)??5000
  for(let v=0;v<=dz;v+=step){
    line(l,y(v),r,y(v));label(l-10,y(v)+5,String(v),'end')
  }
  shape('line',{x1:l,x2:r,y1:y(depth),y2:y(depth),stroke:'var(--accent)','stroke-width':1.3,'stroke-dasharray':'5 4'})
  let path='',connected=false
  values.forEach((v,k)=>{
    if(v===null){connected=false;return}
    path+=(connected?'L':'M')+x(v)+' '+y(z[k]);connected=true
  })
  shape('path',{d:path,stroke:'#7dd3fc','stroke-width':2.5,fill:'none'})
  values.forEach((v,k)=>{
    if(v===null)return
    const node=shape('circle',{cx:x(v),cy:y(z[k]),r:k===i?6:4,stroke:'#e0f2fe',fill:k===i?'var(--accent)':'#0369a1'})
    const title=document.createElementNS(svg.namespaceURI,'title')
    title.textContent=z[k]+' m · '+fmt(v)+' '+unit;node.append(title)
    if(k===i)node.style.filter='drop-shadow(0 0 5px #38bdf8)'
    if(z.length<=8&&(k===0||y(z[k])-y(z[k-1])>=19)){
      const left=x(v)>r-62
      label(x(v)+(left?-11:11),y(z[k])+(i===k?-9:5),fmt(v),left?'end':'start')
    }
  })
}

type Row=(string|number|null)[]
export function downloadSeries(data:Series){
  const {history,forecast,baseline}=data
  const rows:Row[]=[['date_utc','longitude','latitude','depth_m','units','source',
    ...forecast.series.map(s=>[s.provider,s.method,s.batch_date,s.run_time,s.forecast_id].filter(Boolean).join('/'))]]
  const dates=[...history.dates,baseline.date,...forecast.dates]
  dates.forEach((date,i)=>{
    const j=i-history.dates.length
    rows.push([date,...data.cell.center,data.depth_m,data.units,j===0?baseline.value:history.values[i]??null,
      ...forecast.series.map(s=>s.values[j-1]??null)])
  })
  download(data.variable+'-'+baseline.date+'-series',rows)
}
export function downloadProfile({meta:m,center,values}:Profile){
  download(m.variable+'-'+m.selected_time.slice(0,10)+'-profile',[
    ['time_utc','longitude','latitude','depth_m','units','forecast_id',m.variable],
    ...values.map((v,i)=>[m.selected_time,...center,m.depths_m[i],m.units,m.forecast_id??'',v])
  ])
}
function download(name:string,rows:Row[]){
  function quote(v:Row[number]){
    if(v===null)return ''
    const s=typeof v==='string'&&/^[=+@\-\t\r]/.test(v)?"'"+v:String(v)
    return '"'+s.replaceAll('"','""')+'"'
  }
  const csv='\uFEFF'+rows.map(row=>row.map(quote).join(',')).join('\r\n')
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));a.download=name+'.csv';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
