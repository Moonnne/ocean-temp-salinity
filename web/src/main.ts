import 'ol/ol.css'
import './view.css'
import './analysis.css'
import './display.css'
import './management.css'
import {bindUpload,manage} from './management'
import MapView from 'ol/Map'
import View from 'ol/View'
import {defaults} from 'ol/interaction/defaults'
import * as api from './api'
import {demo,styles,element as el,input,button,select,unitLabel,methodLabel} from './types'
import {cover,presentation,status,toast} from './display'
import type {Dataset,Meta,Batch,Mode,Scene,Provider} from './types'
import {readPrefs,savePrefs} from './preferences'
import {colorScale} from './palette'
import {renderer,probe} from './map/raster'
import {sequence,Timeline} from './timeline'
import {labels,buildDock,setTime,options,providerButtons,playState} from './dock'
import {clearPoint,loadPoint,locationLabel} from './points'
import {icons,icon} from './icons'

icons()
cover()
el('demo').hidden=!demo
const prefs=readPrefs()
const view=new View({projection:'EPSG:4326',extent:[-180,-90,180,90],showFullExtent:true,enableRotation:false,
  constrainOnlyCenter:true,minZoom:-3,maxZoom:15,center:[0,0],zoom:1})
const map=new MapView({target:'map',view,layers:[],controls:[],interactions:defaults({onFocusOnly:false})})
let globalResolution=0
const world=()=>view.getResolution()!>=globalResolution-1e-8
function fit(){
  const size=map.getSize()
  if(!size)return
  const top=document.querySelector('header')!.getBoundingClientRect().bottom
  const bottom=size[1]-document.querySelector('footer')!.getBoundingClientRect().top
  const padding=[top,0,bottom,0]
  globalResolution=Math.max(360/size[0],180/Math.max(1,size[1]-top-bottom))
  if(size[1]>top+bottom)view.fit([-180,-90,180,90],{size,padding})
}
fit()
const oldWorld=prefs.world===undefined&&prefs.zoom!==undefined&&
  Math.abs(view.getResolutionForZoom(prefs.zoom)-Math.max(360/innerWidth,180/innerHeight))<1e-7
if(!prefs.world&&!oldWorld&&prefs.center?.length===2&&prefs.center.every(Number.isFinite)&&Number.isFinite(prefs.zoom)&&
    view.getResolutionForZoom(prefs.zoom!)<globalResolution){
  view.setZoom(prefs.zoom!);view.setCenter(prefs.center)
}
const extent=()=>view.calculateExtent(map.getSize())
const viewport=()=>({extent:extent(),resolution:view.getResolution()!,center:view.getCenter()!})
let datasets:Dataset[]=[],catalog:Batch[]=[],batches:Batch[]=[],batch:Batch|undefined,source:Meta|undefined
let dataset='',scene:Scene|undefined,mode:Mode='source',pinned=prefs.point,hover:number[]|undefined
let scale=colorScale('thermal',-2,35,256,0)
let timer=0,seekTimer=0,drawId=0,loading=0
let ready=false
let lastNote='',resume=false
const timeline=new Timeline(viewport,show,status,playState)
const paint=renderer(el('gpu'),el('raster'),el('overlay'),draw)
function notice(s=''){
  if(s&&s!==lastNote)toast(s)
  lastNote=s
}
function save(){
  if(!ready||!scene)return
  savePrefs({dataset,colorDataset:dataset,center:view.getCenter(),zoom:view.getZoom(),world:world(),point:pinned,mode,
    time:select('date').value,depth:timeline.depth,forecastId:batch?.forecast_id,cmoceanPalette:select('palette').value,
    minimum:scale.minimum,maximum:scale.maximum,steps:select('steps').value,opacity:input('opacity').value,lines:input('lines').checked})
}
function draw(){
  if(!drawId)drawId=requestAnimationFrame(()=>{
    drawId=0
    paint(scene,scale,input('lines').checked,map.getSize()!,extent())
    marker();readout()
  })
}
function marker(){
  const pixel=pinned&&map.getPixelFromCoordinate(pinned)
  el('pin').hidden=!pixel
  if(pixel){el('pin').style.left=pixel[0]+'px';el('pin').style.top=pixel[1]+'px'}
}
function readout(){
  const card=el('probe')
  card.hidden=true
  if(!hover||!scene||scene.left.depthIndex<0)return
  const pixel=map.getPixelFromCoordinate(hover)
  if(!pixel)return
  const data=probe(scene,hover)
  if(!data)return
  const {factor,value,box}=data
  const units=unitLabel(scene.left.metadata.units)
  el('coords').textContent=locationLabel(hover)
  el('reading').textContent=Number.isFinite(value)?value.toFixed(2):'缺测'
  el('readingUnit').textContent=Number.isFinite(value)?units:''
  el('sample').textContent=(scene.weight?'时间插值 · ':'')+(factor===1?'1×1 原生值':'3×3 面积加权均值')
  const [w,s,e,n]=box
  el('bounds').textContent=w.toFixed(2)+'° – '+e.toFixed(2)+'° / '+s.toFixed(2)+'° – '+n.toFixed(2)+'°'
  card.hidden=false
  const [x,y]=pixel
  const drawer=el('point').hidden?el('management'):el('point')
  const edge=drawer.hidden?innerWidth:drawer.offsetLeft
  card.style.left=Math.max(6,x+card.offsetWidth+30>edge?x-card.offsetWidth-18:x+18)+'px'
  card.style.top=Math.max(60,y+card.offsetHeight+50>innerHeight?y-card.offsetHeight-16:y+16)+'px'
}
function queryPoint(){
  if(pinned&&scene&&scene.left.depthIndex>=0&&el('management').hidden)loadPoint(scene.left.metadata,timeline.depth,pinned,mode==='source'?undefined:batch)
  else clearPoint()
}
function show(next:Scene|undefined,i:number,note=''){
  const changed=scene?.left!==next?.left
  scene=next
  if(!scene){
    notice(note);clearPoint();select('depth').disabled=true;draw();return
  }
  const {left,weight}=scene,m=left.metadata
  if(!weight){
    const {factor,blockCount=0,bytes=0}=left
    el('layerInfo').textContent='EPSG:4326 · '+view.getResolution()!.toPrecision(4)+'°/px · '+factor+'×'+factor+
      (left.preview?' 预览':'')+'\n'+blockCount+' 块 · 本次解码 '+(bytes/1048576).toFixed(2)+' MiB\n缺测透明，超出范围使用色带端点颜色。'
  }
  setTime(timeline.seq,i,weight)
  if(changed){
    const choices:[string,string][]=m.depths_m.map((z,i)=>[String(i),z.toFixed(3)+' m'])
    if(left.depthIndex<0)choices.push(['-1',timeline.depth.toFixed(3)+' m · 缺层'])
    select('depth').disabled=false
    options('depth',choices,String(left.depthIndex))
    el('unit').textContent=unitLabel(m.units||'单位未提供')
    el('variable').textContent=styles[m.variable]?.label??m.variable
    save();queryPoint()
  }
  notice(left.depthIndex<0?'所选深度缺层':note)
  draw()
}
function colors(){
  const lo=input('low'),hi=input('high')
  hi.setCustomValidity('')
  try{
    scale=colorScale(select('palette').value,lo.valueAsNumber,hi.valueAsNumber,+select('steps').value,+input('opacity').value)
  }catch(e){hi.setCustomValidity((e as Error).message);hi.reportValidity();return}
  el('percent').textContent=input('opacity').value+'%'
  el('ramp').style.background=scale.gradient
  el('ticks').replaceChildren(...Array.from({length:5},(_,i)=>{
    const tick=document.createElement('span')
    tick.textContent=(scale.minimum+(scale.maximum-scale.minimum)*i/4).toFixed(2)
    return tick
  }))
  draw();save()
}
function resetColors(ds:Dataset,initial:boolean){
  const style=styles[ds.variable]??{palette:'gray',range:[0,1]}
  const keep=initial&&(prefs.colorDataset??'global-salinity')===dataset
  const valid=keep&&Number.isFinite(prefs.minimum)&&prefs.maximum!>prefs.minimum!
  select('palette').value=keep&&['thermal','haline','gray'].includes(prefs.cmoceanPalette!)?prefs.cmoceanPalette!:style.palette
  input('low').value=String(valid?prefs.minimum:style.range[0]);input('high').value=String(valid?prefs.maximum:style.range[1])
  if(initial){
    if(['256','6','12','24'].includes(prefs.steps!))select('steps').value=prefs.steps!
    input('opacity').value=prefs.opacity??'0';input('lines').checked=prefs.lines??true
  }
  colors()
}
function selectRun(provider:Provider,preferred?:Batch,methodName?:string){
  const runs=batches.filter(b=>b.provider===provider)
  const method=options('method',Array.from(new Set(runs.map(b=>b.method)),m=>[m,methodLabel(provider,m)]),methodName??preferred?.method??batch?.method)
  const choices=runs.filter(b=>b.method===method)
  batch=choices.find(b=>b.forecast_id===preferred?.forecast_id)??choices.find(b=>b.batch_date===batch?.batch_date)??choices[0]
  options('batch',choices.map(b=>[b.forecast_id,b.batch_date+(b.run_time?' / '+b.run_time.slice(11,16):'')+' · '+b.times.length+' 帧']),batch?.forecast_id)
}
function restart(wanted?:string,keepMissing=false,depth=timeline.depth){
  clearTimeout(timer);clearTimeout(seekTimer)
  resume=false
  providerButtons(batches,batch?.provider,mode,p=>{
    const time=select('date').value
    selectRun(p);restart(time,true)
  })
  const seq=sequence(source,batch,mode)
  const future=seq.times.length-seq.split
  el('coverage').textContent=[
    seq.split?'源场 '+seq.split+' 帧':'',
    mode==='source'?(batches.length?'':'暂无已发布预报'):'预报 '+future+' 帧',
    mode==='combined'&&!future?'切换至仅预报可查看重叠日期':''
  ].filter(Boolean).join(' · ')
  timeline.configure(dataset,seq,source,depth)
  let index=seq.times.indexOf(wanted??'')
  if(index<0&&!keepMissing)index=Math.max(0,seq.split-1)
  buildDock(seq,index,wanted)
  scene=undefined;clearPoint();draw()
  const loop=timeline.loop&&seq.times.length>1
  timeline.seek(index,loop,loop)
}
async function choose(ds:Dataset,initial=false){
  const id=++loading,oldTime=initial?prefs.time:select('date').value,depth=initial?prefs.depth:timeline.depth
  ready=false;timeline.stop();clearTimeout(timer);clearTimeout(seekTimer)
  scene=undefined;clearPoint();draw();notice();status('正在读取图层…')
  dataset=ds.dataset_id
  for(const btn of el('dataset').querySelectorAll('button'))btn.ariaPressed=String(btn.value===dataset)
  batches=catalog.filter(b=>b.dataset_id===dataset)
  const saved=batches.find(b=>b.forecast_id===(initial?prefs.forecastId:batch?.forecast_id))
  const preferred=saved??batches.find(b=>b.provider==='copernicus')??batches[0]
  batch=undefined
  if(preferred)selectRun(preferred.provider,preferred)
  try{
    const result=datasets.some(s=>s.dataset_id===ds.dataset_id)?await api.metadata(ds.dataset_id):undefined
    if(id!==loading)return
    source=result
    const modes:[string,string][]=[]
    if(source&&batch)modes.push(['combined','源场 + 预报'])
    if(source)modes.push(['source','仅源场'])
    if(batch)modes.push(['forecast','仅预报'])
    mode=options('mode',modes,initial?prefs.mode:mode) as Mode
    resetColors(ds,initial)
    ready=true;button('present').disabled=false;restart(oldTime,false,depth??NaN)
    if(initial&&prefs.forecastId&&!saved&&prefs.colorDataset===dataset)updateHint('原批次已不可用，请核对新批次')
  }catch(e){if(id===loading){status('');notice((e as Error).message)}}
}
function updateHint(text:string){
  const btn=button('refresh')
  btn.title=text
  btn.classList.add('update')
  button('manage').title=text
  button('manage').classList.add('update')
  notice(text)
}
function panel(open:boolean){
  el('options').hidden=!open;button('layerToggle').hidden=open
  button('layerToggle').ariaExpanded=String(open)
}
function schedule(){
  if(!ready||timeline.index<0)return
  resume=resume||timeline.playing
  timeline.stop()
  clearTimeout(timer)
  timer=window.setTimeout(()=>{timeline.playing=resume;resume=false;timeline.reload()},90)
}
function bind(){
  const unpin=()=>{pinned=undefined;marker();save();clearPoint();draw()}
  const toggleManage=(open:boolean)=>{
    if(open){
      panel(false)
      if(pinned)unpin()
    }
    manage(open)
    draw()
  }
  map.on('postrender',draw)
  map.on('moveend',()=>{
    if(view.getResolution()!>globalResolution+1e-8){fit();return}
    save();schedule()
  })
  map.on('change:size',()=>{
    if(!map.getSize()?.every(n=>n>0))return
    if(world())fit()
    else {
      const available=document.querySelector('footer')!.getBoundingClientRect().top-document.querySelector('header')!.clientHeight
      globalResolution=Math.max(360/map.getSize()![0],180/Math.max(1,available))
      if(world())fit()
    }
    schedule();labels(timeline.seq,timeline.index)
  })
  map.on('pointermove',e=>{hover=e.dragging?undefined:e.coordinate;readout()})
  el('map').onpointerleave=()=>{hover=undefined;readout()}
  map.on('singleclick',e=>{
    if(!scene||Math.abs(e.coordinate[0])>180||Math.abs(e.coordinate[1])>90)return
    toggleManage(false)
    if(innerWidth<980)panel(false)
    pinned=e.coordinate;hover=undefined;marker();readout();save();queryPoint();draw()
  })
  button('clear').onclick=unpin
  button('plus').onclick=()=>view.animate({zoom:view.getZoom()!+1,duration:240})
  button('minus').onclick=()=>view.animate({zoom:view.getZoom()!-1,duration:240})
  button('home').onclick=fit
  button('layerToggle').onclick=()=>{
    if(innerWidth<980){toggleManage(false);if(pinned)unpin()}
    panel(true)
  }
  button('close').onclick=()=>panel(false)
  button('manage').onclick=()=>toggleManage(el('management').hidden)
  button('closeManage').onclick=()=>toggleManage(false)
  button('info').onclick=()=>{
    const details=el('layerInfo')
    details.hidden=!details.hidden
    button('info').ariaExpanded=String(!details.hidden)
  }
  button('startUpload').onclick=()=>{
    toggleManage(true)
    select('uploadDataset').focus()
  }
  el('point').addEventListener('animationend',draw)
  for(const id of ['palette','steps','opacity','lines','low','high'])el(id).oninput=colors
  button('reset').onclick=()=>{savePrefs();location.reload()}
  button('refresh').onclick=()=>{save();location.reload()}
  select('mode').onchange=()=>{mode=select('mode').value as Mode;restart(select('date').value)}
  select('method').onchange=()=>{
    if(batch){selectRun(batch.provider,undefined,select('method').value);restart(select('date').value,true)}
  }
  select('batch').onchange=()=>{batch=batches.find(b=>b.forecast_id===select('batch').value);restart(select('date').value,true)}
  select('depth').onchange=()=>{
    if(!scene)return
    const depth=scene.left.metadata.depths_m[+select('depth').value]
    if(depth!==undefined)restart(select('date').value,false,depth)
  }
  const seek=(i:number,autoplay=false)=>{
    clearTimeout(timer);clearTimeout(seekTimer)
    resume=false
    timeline.seek(i,autoplay)
  }
  presentation(active=>{
    timeline.loop=active
    panel(false);toggleManage(false)
    const n=timeline.seq.times.length
    if(n)seek(active&&(timeline.index<0||timeline.index===n-1)?0:timeline.index,active&&n>1)
    labels(timeline.seq,timeline.index);draw()
  },()=>{panel(false);toggleManage(false);if(pinned)unpin()})
  select('date').onchange=()=>seek(timeline.seq.times.indexOf(select('date').value))
  button('play').onclick=()=>{
    const i=timeline.index
    if(timeline.playing)seek(i)
    else seek(i<0||i>=timeline.seq.times.length-1?0:i,true)
  }
  const slider=input('timeline')
  slider.oninput=()=>{
    timeline.stop();clearTimeout(timer);clearTimeout(seekTimer)
    const i=slider.valueAsNumber
    setTime(timeline.seq,i,0)
    seekTimer=window.setTimeout(()=>seek(i),65)
  }
  slider.onchange=()=>seek(slider.valueAsNumber)
  window.addEventListener('pagehide',()=>{clearTimeout(timer);clearTimeout(seekTimer);timeline.stop();clearPoint()})
  window.addEventListener('pageshow',e=>{if(e.persisted){timeline.reload();queryPoint()}})
}
async function init(){
  bind();status('正在读取数据目录…')
  void bindUpload()
  const [sources,directory]=await Promise.all([api.sources(),api.catalog()])
  datasets=sources;catalog=directory.batches??[]
  const entries=new Map([...sources,...catalog].map(d=>[d.dataset_id,d]))
  if(!entries.size){
    status('')
    el('empty').hidden=false
    document.body.classList.add('noData')
    return
  }
  const sorted=Array.from(entries.values()).sort((a,b)=>a.variable.localeCompare(b.variable)).reverse()
  for(const ds of sorted){
    const btn=document.createElement('button')
    btn.value=ds.dataset_id
    btn.innerHTML=icon(ds.variable==='thetao'?'temp':'drop')
    btn.append(ds.variable==='thetao'?'温度':ds.variable==='so'?'盐度':ds.variable)
    btn.onclick=()=>{if(dataset!==ds.dataset_id||!ready)choose(ds)}
    el('dataset').append(btn)
  }
  await choose(entries.get(prefs.dataset??'')??sorted[0],true)
  if(!demo)setInterval(async()=>{
    if(document.hidden)return
    try{
      const latest=await api.catalog(directory.tag)
      if(latest.batches&&latest.tag!==directory.tag)updateHint('预报有更新，可刷新目录')
    }catch{updateHint('预报目录暂不可用')}
  },60000)
}
init().catch(e=>{status('');notice(e.message)})
