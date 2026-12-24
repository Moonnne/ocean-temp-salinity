import 'ol/ol.css'
import {depthRail,palettePicker,scaleBar} from './workbench'
import {geographic,near} from './map/world'
import {onLand} from './map/atlas'
import './view.css'
import './analysis.css'
import './display.css'
import './management.css'
import {bindUpload,manage} from './management'
import MapView from 'ol/Map'
import View from 'ol/View'
import {inAndOut} from 'ol/easing'
import {defaults} from 'ol/interaction/defaults'
import * as api from './api'
import {discover,forecastsChanged,type Directory} from './catalog'
import {utcDay,styles,element as el,input,button,select,unitLabel,methodLabel} from './types'
import {presentation,status,toast} from './display'
import type {Dataset,Meta,Forecast,Mode,Scene,Provider} from './types'
import {readPrefs,savePrefs} from './preferences'
import {colorScale} from './palette'
import {renderer,probe} from './map/raster'
import {sequence,Timeline} from './timeline'
import {labels,buildDock,setTime,options,providerButtons,playState,bindTransport} from './dock'
import {clearPoint,loadPoint,locationLabel,followFrame} from './points'
import {icons,icon} from './icons'

icons()
const prefs=readPrefs(),updateRail=depthRail(),updatePalette=palettePicker()
function fold(id:'dock'|'depthPanel',closed:boolean){
  const isDock=id==='dock',toggle=button(isDock?'dockToggle':'depthToggle')
  toggle.ariaExpanded=String(!closed)
  toggle.ariaLabel=toggle.title=(closed?'展开':'收起')+(isDock?'时间轴':'深度条')
  if(isDock){
    el('timeTip').hidden=true
    document.body.classList.toggle('dockClosed',closed)
    el(id).inert=closed||el(id).ariaBusy==='true'
  }else el(id).inert=closed
}
fold('dock',prefs.dockClosed===true)
fold('depthPanel',prefs.depthClosed===true)
let smooth=prefs.smooth??true
input('contours').checked=prefs.contours??true
input('names').checked=prefs.names??true
const view=new View({projection:'EPSG:4326',extent:[-Infinity,-90,Infinity,90],multiWorld:true,
  showFullExtent:true,enableRotation:false,smoothExtentConstraint:false,smoothResolutionConstraint:false,
  minZoom:-3,maxZoom:10.5,center:[0,0],zoom:1})
const map=new MapView({target:'map',view,layers:[],controls:[],interactions:defaults({onFocusOnly:false})})
let globalResolution=0
const world=()=>view.getResolution()!>=globalResolution-1e-8
// Use the target layout during transitions so the map never follows intermediate panel positions.
const dockHeight=()=>document.body.classList.contains('dockClosed')?0:el('dock').offsetHeight
const layerWidth=()=>el('options').hidden?0:el('options').offsetWidth
function resizeWorld(reset:boolean){
  const size=map.getSize()
  if(!size?.every(v=>v>0))return
  const top=document.querySelector('header')!.getBoundingClientRect().bottom
  const end=size[1]-dockHeight()
  globalResolution=Math.max(360/size[0],180/Math.max(1,end-top))
  view.setMinZoom(Math.log2(360/256/globalResolution))
  if(reset){
    view.setResolution(globalResolution)
    view.setCenter([0,0])
  }
}
resizeWorld(true)
if(prefs.center?.length===2&&prefs.center.every(Number.isFinite)&&Number.isFinite(prefs.zoom)&&
    (prefs.world||view.getResolutionForZoom(prefs.zoom!)<globalResolution)){
  if(!prefs.world)view.setZoom(prefs.zoom!)
  view.setCenter(geographic(prefs.center))
}
const extent=()=>view.calculateExtent(map.getSize())
const viewport=()=>({extent:extent(),resolution:view.getResolution()!,center:view.getCenter()!})
let directory:Directory,metadataRequest:AbortController|undefined
let forecasts:Forecast[]=[],forecast:Forecast|undefined,source:Meta|undefined
let dataset='',scene:Scene|undefined,mode:Mode='source',pinned=prefs.point,hover:number[]|undefined
let scale=colorScale('thermal',-2,35,256,0)
let hoverLand=false,hoverFrame=0,timer=0,drawId=0,loading=0
let cancelDrag=()=>{}
let ready=false
let lastNote='',resume=false
let baseDate=utcDay()
const frameTime=()=>timeline.seq.times[timeline.index]
const timeline=new Timeline(viewport,show,status,playState)
const paint=renderer(el('gpu'),el('raster'),el('overlay'),draw)
function bootError(message:string){
  if(!document.body.classList.contains('boot')){
    notice(message)
    button('retryFrame').hidden=false
    return
  }
  const retry=button('startUpload')
  el('empty').querySelector('h2')!.textContent='地图加载失败'
  el('empty').querySelector('p')!.textContent=message+'，请检查数据服务连接。'
  retry.textContent='重新加载'
  retry.onclick=()=>location.reload()
  el('empty').hidden=false
  document.body.classList.add('noData')
  status('')
}
function notice(s=''){
  if(s&&s!==lastNote)toast(s)
  lastNote=s
}
function save(){
  if(!ready||!scene)return
  savePrefs({dataset,colorDataset:dataset,center:geographic(view.getCenter()!),zoom:view.getZoom(),world:world(),point:pinned&&geographic(pinned),mode:directory.warning?prefs.mode:mode,
    depth:timeline.depth,forecastId:directory.warning?prefs.forecastId:forecast?.forecast_id,cmoceanPalette:select('palette').value,
    dockClosed:document.body.classList.contains('dockClosed'),depthClosed:el('depthPanel').inert,
    smooth,names:input('names').checked,contours:input('contours').checked,
    minimum:scale.minimum,maximum:scale.maximum,steps:select('steps').value,opacity:String(100-Number(input('opacity').value)),lines:input('lines').checked})
}
function draw(){
  if(!drawId)drawId=requestAnimationFrame(()=>{
    drawId=0
    const drawer=document.querySelector<HTMLElement>('#point:not([hidden]),#management:not([hidden])')
    const right=drawer?innerWidth-drawer.offsetLeft+12:100
    paint(scene,scale,{smooth,moving:view.getAnimating()||view.getInteracting(),lines:input('lines').checked,names:input('names').checked,
      contours:input('contours').checked,left:layerWidth(),right,bottom:innerHeight-dockHeight()},map.getSize()!,extent())
    scaleBar(view.getResolution()!,view.getCenter()![1],view.getMinResolution())
    button('minus').disabled=world()
    button('plus').disabled=view.getResolution()!<=view.getMinResolution()+1e-9
    marker()
    if(!hoverFrame&&lastProbe!==scene?.left)readout()
    else if(!hoverFrame&&hover&&scene&&scene.left.depthIndex>=0&&!el('probe').hidden&&!hoverLand){
      const value=probe(scene,hover)?.value
      const text=value!==undefined&&Number.isFinite(value)?value.toFixed(2):'缺测'
      if(el('reading').textContent!==text)el('reading').textContent=text
      const badge=el('readingEstimate'),estimated=scene.weight>0&&text!=='缺测'
      if(badge.hidden===estimated)badge.hidden=!estimated
      el('readingUnit').textContent=text==='缺测'?'':unitLabel(scene.left.metadata.units)
    }
  })
}
function marker(){
  if(pinned){
    const [west,,east]=extent()
    if(pinned[0]<west||pinned[0]>east)pinned=[near(pinned[0],view.getCenter()![0]),pinned[1]]
  }
  const pixel=pinned&&map.getPixelFromCoordinate(pinned)
  el('pin').hidden=!pixel
  if(pixel){el('pin').style.left=pixel[0]+'px';el('pin').style.top=pixel[1]+'px'}
}
let lastProbe:Scene['left']|undefined
function readout(){
  lastProbe=scene?.left
  const card=el('probe')
  if(!scene||!hover||Math.abs(hover[1])>90){card.hidden=true;return}
  const m=scene.left
  const pixel=map.getPixelFromCoordinate(hover)
  if(!pixel){card.hidden=true;return}
  const data=probe(scene,hover),land=hoverLand
  el('coords').textContent=locationLabel(geographic(hover))
  el('readingUnit').textContent=el('bounds').textContent=''
  if(land||!data||m.depthIndex<0){
    el('reading').textContent=land?'陆地':m.depthIndex<0?'缺层':hover[1]<m.metadata.latitude_edges.at(-1)!?'缺测':'加载中'
  }else{
    const {value,box}=data
    el('reading').textContent=Number.isFinite(value)?value.toFixed(2):'缺测'
    el('readingUnit').textContent=Number.isFinite(value)?unitLabel(m.metadata.units):''
    const [w,s,e,n]=box
    el('bounds').textContent=w.toFixed(2)+'° – '+e.toFixed(2)+'° / '+s.toFixed(2)+'° – '+n.toFixed(2)+'°'
  }
  el('readingEstimate').hidden=!scene.weight||land||!Number.isFinite(data?.value)
  card.hidden=false
  const [x,y]=pixel
  const drawer=el('point').hidden?el('management'):el('point')
  const edge=drawer.hidden?innerWidth-98:drawer.offsetLeft-8
  card.style.left=Math.max(6,x+card.offsetWidth+30>edge?x-card.offsetWidth-18:x+18)+'px'
  card.style.top=Math.max(54,y+card.offsetHeight+24>innerHeight-dockHeight()?y-card.offsetHeight-16:y+16)+'px'
}
function queryPoint(){
  if(pinned&&scene&&scene.left.depthIndex>=0&&el('management').hidden)loadPoint(scene.left.metadata,timeline.depth,geographic(pinned),baseDate,mode==='source'?undefined:forecast)
  else clearPoint()
}
function show(next:Scene|undefined,i:number,note=''){
  const changed=scene?.left!==next?.left
  scene=next
  followFrame(scene)
  button('retryFrame').hidden=true
  if(!scene){
    el('rail').hidden=true
    if(timeline.seq.times[i])setTime(timeline.seq,i,0)
    if(note)bootError(note)
    clearPoint();select('depth').disabled=true;draw();return
  }
  const {left,weight}=scene,m=left.metadata
  if(!weight&&changed){
    const {factor}=left
    button('raw').title=factor===1?'显示原生 1×1 网格':'当前为 3×3 面积加权均值，放大后可查看原生格点'
    const grid=m.width===4320?'1/12°':m.width+' × '+m.height
    el('layerInfo').textContent=grid+' · EPSG:4326 · '+factor+'×'+factor+(factor===1?'':' 面积加权均值')
  }
  setTime(timeline.seq,i,weight)
  if(changed){
    const choices:[string,string][]=m.depths_m.map((z,i)=>[String(i),z.toFixed(3)+' m'])
    if(left.depthIndex<0)choices.push(['-1',timeline.depth.toFixed(3)+' m · 缺层'])
    el('rail').inert=false
    select('depth').disabled=false
    options('depth',choices,String(left.depthIndex))
    m.depths_m.forEach((z,j)=>select('depth').options[j].dataset.metres=String(z))
    updateRail(m.depths_m,left.depthIndex)
    el('unit').textContent=unitLabel(m.units||'单位未提供')
    el('variable').textContent=styles[m.variable]?.label??m.variable
    save();queryPoint()
  }
  notice(left.depthIndex<0?'所选深度缺层':note)
  draw()
}
function colors(){
  updatePalette()
  button('smooth').ariaPressed=String(smooth);button('raw').ariaPressed=String(!smooth)
  const lo=input('low'),hi=input('high')
  hi.setCustomValidity('')
  try{
    scale=colorScale(select('palette').value,lo.valueAsNumber,hi.valueAsNumber,+select('steps').value,100-Number(input('opacity').value))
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
  select('palette').value=keep&&Array.from(select('palette').options).some(o=>o.value===prefs.cmoceanPalette)?prefs.cmoceanPalette!:style.palette
  input('low').value=String(valid?prefs.minimum:style.range[0]);input('high').value=String(valid?prefs.maximum:style.range[1])
  if(initial){
    if(['256','6','12','24'].includes(prefs.steps!))select('steps').value=prefs.steps!
    input('opacity').value=String(100-Number(prefs.opacity??0));input('lines').checked=prefs.lines??true
  }
  colors()
}
function selectRun(provider:Provider,preferred?:Forecast,methodName?:string){
  const runs=forecasts.filter(b=>b.provider===provider)
  const method=options('method',Array.from(new Set(runs.map(b=>b.method)),m=>[m,methodLabel(provider,m)]),methodName??preferred?.method??forecast?.method)
  const choices=runs.filter(b=>b.method===method)
  forecast=choices.find(b=>b.forecast_id===preferred?.forecast_id)??choices[0]
}
function restart(wanted?:string,depth=timeline.depth){
  clearTimeout(timer);cancelDrag()
  resume=false
  providerButtons(forecasts,forecast?.provider,mode,p=>{
    const time=frameTime()
    selectRun(p);restart(time)
  })
  const all=sequence(source,forecast,mode).times
  const calendar=input('date')
  let seq=sequence(source,forecast,mode,baseDate)
  // Offline archives can lie completely outside today's window.
  if(!seq.times.length&&all.length){
    const gap=(time:string)=>Math.abs(Date.parse(time.slice(0,10))-Date.parse(baseDate))
    const nearest=all.reduce((a,b)=>gap(a)<=gap(b)?a:b)
    baseDate=nearest.slice(0,10)
    seq=sequence(source,forecast,mode,baseDate)
    toast('所选窗口无数据，已定位到 '+baseDate)
  }
  const first=all[0]?.slice(0,10)??baseDate,last=all.at(-1)?.slice(0,10)??baseDate
  calendar.min=first<baseDate?first:baseDate
  calendar.max=last>baseDate?last:baseDate
  const future=seq.times.length-seq.split
  el('coverage').textContent=[
    seq.split?'源场 '+seq.split+' 帧':'',
    mode==='source'?(forecasts.length?'':'暂无已发布预报'):'预报 '+future+' 帧',
    mode==='combined'&&!future?'切换至仅预报可查看重叠日期':''
  ].filter(Boolean).join(' · ')
  timeline.configure(dataset,seq,source,depth)
  let index=seq.times.indexOf(wanted??'')
  if(index<0&&seq.times.length){
    const target=Date.parse(wanted??baseDate)
    const distance=(i:number)=>Math.abs(Date.parse(seq.times[i])-target)
    index=0
    for(let i=1;i<seq.times.length;i++)if(distance(i)<distance(index))index=i
  }
  buildDock(seq,index,baseDate)
  scene=undefined;clearPoint();draw()
  el('rail').inert=true
  button('retryFrame').hidden=true
  timeline.seek(index)
}
function layerBusy(busy:boolean){
  el('dock').ariaBusy=String(busy)
  el('dock').inert=busy||document.body.classList.contains('dockClosed')
  select('method').disabled=select('mode').disabled=button('present').disabled=busy
  el('rail').inert=select('depth').disabled=true
}
async function choose(ds:Dataset,initial=false,refresh=false){
  const id=++loading,oldTime=initial?undefined:frameTime(),depth=initial?prefs.depth:timeline.depth
  metadataRequest?.abort()
  const controller=metadataRequest=new AbortController()
  ready=false;resume=false;timeline.stop();clearTimeout(timer);cancelDrag()
  layerBusy(true)
  button('retryFrame').hidden=true
  scene=undefined;clearPoint();draw();notice();status('正在读取图层…')
  dataset=ds.dataset_id
  for(const btn of el('dataset').querySelectorAll('button'))btn.ariaPressed=String(btn.value===dataset)
  const oldProvider=forecast?.provider
  forecasts=directory.forecasts.filter(b=>b.dataset_id===dataset)
  const saved=forecasts.find(b=>b.forecast_id===(initial?prefs.forecastId:forecast?.forecast_id))
  const preferred=saved??forecasts.find(b=>b.provider===oldProvider)??forecasts.find(b=>b.provider==='copernicus')??forecasts[0]
  forecast=undefined
  if(preferred)selectRun(preferred.provider,preferred)
  try{
    const hasSource=directory.sources.some(s=>s.dataset_id===dataset)
    const result=hasSource?await api.metadata(dataset,undefined,controller.signal):undefined
    if(id!==loading)return
    source=result
    const modes:[string,string][]=[]
    if(source&&forecast)modes.push(['combined','源场 + 预报'])
    if(source)modes.push(['source','仅源场'])
    if(forecast)modes.push(['forecast','仅预报'])
    mode=options('mode',modes,initial?prefs.mode:mode) as Mode
    if(!refresh)resetColors(ds,initial)
    ready=true;layerBusy(false);restart(oldTime,depth??NaN)
    if(initial&&prefs.forecastId&&!saved&&prefs.colorDataset===dataset)updateHint('原预报不可用，请核对当前来源')
  }catch(e){
    if(id===loading){status('');el('rail').hidden=true;bootError((e as Error).message)}
  }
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
  button('layerToggle').ariaExpanded=String(open);draw()
}
function schedule(){
  if(!ready||timeline.index<0)return
  resume=resume||timeline.playing
  timeline.stop()
  clearTimeout(timer)
  timer=window.setTimeout(()=>{timeline.playing=resume;resume=false;timeline.reload()},90)
}
function bind(){
  button('retryFrame').onclick=()=>{
    const active=directory.entries.find(d=>d.dataset_id===dataset)
    if(active)void choose(active,false,ready)
  }
  const unpin=()=>{pinned=undefined;marker();save();clearPoint();draw()}
  const toggleManage=(open:boolean)=>{
    if(open){
      void bindUpload()
      if(innerWidth<1000)panel(false)
      if(pinned)unpin()
    }
    manage(open)
    draw()
  }
  const motion=matchMedia('(prefers-reduced-motion: reduce)')
  const duration=(ms:number)=>motion.matches?0:ms
  function returnToWorld(){
    view.cancelAnimations()
    const start=view.getResolution()!,ratio=globalResolution/start
    // Smooth the zoom across large scale changes, using the nearest wrapped world.
    view.animate({
      center:[near(0,view.getCenter()![0]),0],resolution:globalResolution,
      duration:duration(620),
      easing:Math.abs(ratio-1)<1e-6?inAndOut:t=>(ratio**inAndOut(t)-1)/(ratio-1)
    })
  }
  map.on('movestart',()=>{hover=undefined;el('probe').hidden=true})
  el('map').addEventListener('wheel',()=>{hover=undefined},{passive:true})
  map.on('postrender',draw)
  map.on('moveend',()=>{
    draw()
    save();schedule()
  })
  map.on('change:size',()=>{
    resizeWorld(world())
    schedule();labels(timeline.seq,timeline.index)
  })
  map.on('pointermove',e=>{
    hover=e.dragging?undefined:e.coordinate
    if(!hoverFrame)hoverFrame=requestAnimationFrame(()=>{
      hoverFrame=0
      hoverLand=!!hover&&onLand(geographic(hover))
      readout()
    })
  })
  el('map').onpointerleave=()=>{hover=undefined;el('probe').hidden=true}
  map.on('singleclick',e=>{
    if(!scene||Math.abs(e.coordinate[1])>90)return
    if(onLand(geographic(e.coordinate))){toast('陆地 · 请选择海洋格点');return}
    toggleManage(false)
    if(innerWidth<1000)panel(false)
    pinned=e.coordinate;hover=undefined;marker();readout();save();queryPoint();draw()
  })
  button('dockToggle').onclick=()=>{
    const fit=world(),center=view.getCenter()
    fold('dock',!el('dock').inert)
    resizeWorld(fit)
    if(fit&&center)view.setCenter(center)
    labels(timeline.seq,timeline.index)
    draw();save()
  }
  button('depthToggle').onclick=()=>{
    fold('depthPanel',!el('depthPanel').inert)
    save()
  }
  button('clear').onclick=unpin
  button('plus').onclick=()=>{view.animate({zoom:view.getZoom()!+1,duration:duration(240)})}
  button('minus').onclick=()=>{view.animate({zoom:view.getZoom()!-1,duration:duration(240)})}
  button('home').onclick=returnToWorld
  button('layerToggle').onclick=()=>{
    if(innerWidth<1000){toggleManage(false);if(pinned)unpin()}
    panel(true)
  }
  button('close').onclick=()=>panel(false)
  button('manage').onclick=()=>toggleManage(el('management').hidden)
  button('closeManage').onclick=()=>toggleManage(false)
  button('info').onclick=()=>{
    const details=el('layerInfo')
    details.hidden=!details.hidden
    button('info').ariaExpanded=String(!details.hidden)
    button('info').title=details.hidden?'图层详情':'收起详情'
  }
  button('startUpload').onclick=()=>{
    toggleManage(true)
    select('uploadDataset').focus()
  }
  for(const id of ['palette','steps','opacity','low','high'])el(id).oninput=colors
  for(const id of ['lines','contours','names'])input(id).onchange=()=>{draw();save()}
  button('smooth').onclick=()=>{smooth=true;colors()}
  button('raw').onclick=()=>{smooth=false;colors()}
  button('reset').onclick=()=>{savePrefs();location.reload()}
  button('refresh').onclick=()=>{save();location.reload()}
  select('mode').onchange=()=>{mode=select('mode').value as Mode;restart(frameTime())}
  select('method').onchange=()=>{
    if(forecast){selectRun(forecast.provider,undefined,select('method').value);restart(frameTime())}
  }
  select('depth').onchange=()=>{
    if(!ready||select('depth').disabled)return
    const depth=select('depth').selectedOptions[0]?.dataset.metres
    if(!depth)return
    const depthM=Number(depth)
    if(Number.isFinite(depthM))restart(frameTime(),depthM)
  }
  const calendar=input('date')
  calendar.onchange=()=>{
    if(!ready||!calendar.value||!calendar.validity.valid){calendar.value=baseDate;return}
    baseDate=calendar.value
    restart()
  }
  calendar.onblur=()=>{if(!calendar.value||!calendar.validity.valid)calendar.value=baseDate}
  const {cancelScrub}=bindTransport(timeline,()=>ready,()=>{
    clearTimeout(timer);resume=false
  })
  cancelDrag=cancelScrub
  presentation(()=>{
    toggleManage(false)
    labels(timeline.seq,timeline.index);draw()
  },()=>{if(pinned)unpin();else if(!el('management').hidden)toggleManage(false);else panel(false)})
  const narrow=matchMedia('(max-width:999px)')
  narrow.addEventListener('change',e=>{if(e.matches)panel(false)})
  window.addEventListener('pagehide',()=>{metadataRequest?.abort();clearTimeout(timer);cancelDrag();timeline.stop();clearPoint()})
  window.addEventListener('pageshow',e=>{
    if(!e.persisted)return
    if(!ready){location.reload();return}
    timeline.reload();queryPoint()
  })
}
function renderDatasets(){
  const buttons=directory.entries.map(ds=>{
    const btn=document.createElement('button')
    btn.value=ds.dataset_id
    btn.ariaPressed=String(dataset===ds.dataset_id)
    btn.innerHTML=icon(ds.variable==='thetao'?'temp':'drop')
    const name=styles[ds.variable]?.label??ds.variable
    btn.append(name);btn.title='显示'+name
    btn.onclick=()=>{if(dataset!==ds.dataset_id||!ready)void choose(ds)}
    return btn
  })
  el('dataset').replaceChildren(...buttons)
}

let checking=false
async function refreshDirectory(){
  if(document.hidden||checking||!ready||timeline.playing)return
  const token=loading
  checking=true
  try{
    const latest=await discover(directory)
    const hasSource=latest.sources.some(d=>d.dataset_id===dataset)
    const current=source&&hasSource&&!latest.warning?await api.metadata(dataset,new URLSearchParams({include_grid:'false'})):undefined
    if(token!==loading||!ready||timeline.playing)return
    if(!latest.entries.length){updateHint('暂无可用数据，请刷新目录');return}
    const changed=forecastsChanged(directory,latest,dataset)||!!source!==hasSource||
      (current&&(current.version!==source?.version||current.times.join()!==source?.times.join()))
    const active=latest.entries.find(d=>d.dataset_id===dataset)
    const buttonsChanged=latest.entries.map(d=>d.dataset_id).join()!==directory.entries.map(d=>d.dataset_id).join()
    const recovered=directory.warning&&!latest.warning
    directory=latest
    if(buttonsChanged)renderDatasets()
    if(latest.warning)notice(latest.warning)
    if(!changed&&active&&!recovered)return
    const time=frameTime()
    if(recovered)mode=(['combined','forecast','source'].includes(prefs.mode??'')?prefs.mode:'combined') as Mode
    await choose(active??latest.entries[0],false,!!active)
    if(time&&!timeline.seq.times.includes(time))updateHint('所选日期已移出预报窗口')
  }catch{updateHint('数据目录暂不可用')}
  finally{checking=false}
}

async function init(){
  if(innerWidth<=760||innerHeight<580)panel(false)
  bind();status('正在读取数据目录…')
  directory=await discover()
  if(!directory.entries.length){
    status('')
    el('empty').hidden=false
    document.body.classList.add('noData')
    return
  }
  renderDatasets()
  await choose(directory.entries.find(d=>d.dataset_id===prefs.dataset)??directory.entries[0],true)
  if(directory.warning)notice(directory.warning)
  setInterval(refreshDirectory,60000)
}
init().catch(e=>bootError(e.message))
