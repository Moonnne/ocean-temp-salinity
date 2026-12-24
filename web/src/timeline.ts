import * as api from './api'
import type {Forecast,Frame,Meta,Mode,Scene} from './types'
import {TileLoader} from './map/tiles'
import type {Viewport} from './map/tiles'

export type Sequence={times:string[];split:number;forecast?:Forecast}
export function sequence(source:Meta|undefined,forecast:Forecast|undefined,mode:Mode,base?:string):Sequence{
  const past=mode==='forecast'?[]:source?.times??[]
  const last=past.at(-1)?.slice(0,10)??''
  const future=mode==='source'?[]:forecast?.times.filter(t=>t.slice(0,10)>last)??[]
  const center=Date.parse(base??'')
  const inside=(stamp:string)=>!base||Math.abs(Date.parse(stamp.slice(0,10))-center)<=7*86400000
  const visible=past.filter(inside)
  return {times:[...visible,...future.filter(inside)],split:visible.length,forecast}
}
export class Timeline {
  private controller?:AbortController
  private clock=0
  private cache=new Map<number,Frame>()
  private loader=new TileLoader()
  private meta?:Meta
  private displayed?:Frame
  private viewKey=""
  playing=false
  loop=false
  speed=1
  index=0
  depth=0
  dataset=''
  seq:Sequence={times:[],split:0}
  constructor(private view:()=>Viewport,private show:(s:Scene|undefined,index:number,note?:string)=>void,
    private status:(s:string,ready?:number,total?:number)=>void,private toggle:(active:boolean)=>void){}
  configure(dataset:string,seq:Sequence,source:Meta|undefined,depth:number){
    this.stop()
    this.seq=seq;this.dataset=dataset;this.depth=depth;this.meta=source
    this.cache.clear();this.displayed=undefined
  }
  stop(){
    this.controller?.abort()
    cancelAnimationFrame(this.clock)
    this.playing=false;this.toggle(false)
  }
  reload(){
    if(this.index>=0)this.seek(this.index,this.playing)
  }
  private async metadata(i:number,signal:AbortSignal){
    const {times,split,forecast}=this.seq,time=times[i],b=i>=split?forecast:undefined
    const m=this.meta
    if(m?.selected_time===time&&m.forecast_id===b?.forecast_id&&(!b||m.version===b.versions[time]))return m
    const p=new URLSearchParams({time})
    if(m?.grid_id)p.set('include_grid','false')
    if(b)p.set('forecast_id',b.forecast_id)
    let result=await api.metadata(this.dataset,p,signal)
    signal.throwIfAborted()
    if(!result.longitude_edges){
      if(m&&m.grid_id===result.grid_id){
        result.longitude_edges=m.longitude_edges;result.latitude_edges=m.latitude_edges
      }else{
        p.delete('include_grid')
        result=await api.metadata(this.dataset,p,signal)
      }
    }
    if(b&&result.version!==b.versions[time])throw Error('预报已更新，请刷新目录')
    return result
  }
  seek(index:number,autoplay=false){
    this.stop()
    this.index=index
    if(index<0){this.show(undefined,index,'所选来源缺少该时次');return}
    this.playing=autoplay;this.toggle(autoplay)
    const controller=this.controller=new AbortController(),signal=controller.signal
    const view=this.view(),{times}=this.seq
    const key=[view.resolution,...view.extent].join('/')
    if(this.viewKey!==key){this.cache.clear();this.viewKey=key}
    for(const [i,frame] of this.cache){
      if(autoplay?frame.factor===1&&frame.tiles.size>32:frame.preview)this.cache.delete(i)
    }
    const load=async(i:number)=>{
      const cached=this.cache.get(i)
      if(cached)return cached
      const m=await this.metadata(i,signal)
      signal.throwIfAborted()
      if(!Number.isFinite(this.depth))this.depth=m.depths_m[0]
      const field=await this.loader.load(m,this.depth,view,signal,autoplay,this.displayed,(ready,total)=>{
        if(i===this.index&&ready<total)this.status('正在加载地图…',ready,total)
      })
      signal.throwIfAborted()
      this.cache.set(i,field)
      while(this.cache.size>3)this.cache.delete(this.cache.keys().next().value!)
      return field
    }
    const failed=(e:Error)=>{
      if(signal.aborted)return
      this.stop();this.cache.clear();this.displayed=undefined;this.status('')
      this.show(undefined,this.index,e.message)
    }
    const segment=async(i:number,prefetched?:Promise<Frame>)=>{
      this.index=i;this.status('正在读取温盐场…')
      const left=await load(i)
      signal.throwIfAborted()
      this.displayed=left
      this.meta=left.metadata
      this.show({left,weight:0},i);this.status('')
      if(!autoplay||i===times.length-1){
        if(autoplay&&this.loop&&times.length>1){
          // Never interpolate across the boundary between the last and first frame.
          const timer=setTimeout(()=>this.seek(0,true),1500/this.speed)
          signal.addEventListener('abort',()=>clearTimeout(timer),{once:true})
        }else if(autoplay&&left.preview)this.seek(i)
        else this.stop()
        return
      }
      const right=await (prefetched??load(i+1))
      signal.throwIfAborted()
      const next=i+2<times.length?load(i+2):undefined
      next?.catch(()=>{})
      const reason=Date.parse(times[i+1])-Date.parse(times[i])>86400000?'跨缺日，保留起始帧':
        left.metadata.units!==right.metadata.units?'单位不同，保留起始帧':
        left.depthIndex<0||right.depthIndex<0?'所选深度缺层':''
      // At most 60 draws/s even on 144/240 Hz displays. Keep elapsed time, not frame count.
      let last=performance.now(),fraction=0,painted=-Infinity,held=false
      const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches
      const tick=(now:number)=>{
        if(signal.aborted)return
        fraction+=Math.max(0,Math.min(now-last,100))*this.speed/1500;last=now
        if(fraction>=1)segment(i+1,next).catch(failed)
        else{
          if(now-painted>=1000/60-1){
            painted=now
            if(!reason&&!reduced)this.show({left,right,weight:fraction},i)
            else if(!held){this.show({left,weight:0},i,reason);held=true}
          }
          this.clock=requestAnimationFrame(tick)
        }
      }
      this.clock=requestAnimationFrame(tick)
    }
    segment(index).catch(failed)
  }
}
