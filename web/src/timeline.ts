import * as api from './api'
import type {Batch,Frame,Meta,Mode,Scene} from './types'
import {TileLoader} from './map/tiles'
import type {Viewport} from './map/tiles'

export type Sequence={times:string[];split:number;batch?:Batch}
export function sequence(source:Meta|undefined,batch:Batch|undefined,mode:Mode):Sequence{
  const past=mode==='forecast'?[]:source?.times??[]
  const last=past.at(-1)?.slice(0,10)??''
  const future=mode==='source'?[]:batch?.times.filter(t=>t.slice(0,10)>last)??[]
  return {times:[...past,...future],split:past.length,batch}
}
export class Timeline {
  private controller?:AbortController
  private clock=0
  private cache=new Map<number,Frame>()
  private loader=new TileLoader()
  private meta?:Meta
  private animated=false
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
    this.cache.clear();this.loader.clear();this.animated=false
  }
  stop(){
    this.controller?.abort()
    cancelAnimationFrame(this.clock)
    this.playing=false;this.toggle(false)
  }
  reload(){
    this.cache.clear()
    if(this.index>=0)this.seek(this.index,this.playing,this.animated)
  }
  private async metadata(i:number,signal:AbortSignal){
    const {times,split,batch}=this.seq,time=times[i],b=i>=split?batch:undefined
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
  seek(index:number,autoplay=false,animated=true){
    this.stop()
    this.index=index
    if(index<0){this.show(undefined,index,'所选批次缺少该时次');return}
    this.playing=autoplay;this.toggle(autoplay)
    this.animated=animated
    const controller=this.controller=new AbortController(),signal=controller.signal
    const view=this.view(),{times}=this.seq
    if(animated)this.loader.clear()
    for(const [i,frame] of this.cache){
      if(autoplay?frame.factor===1&&frame.tiles.size>32:frame.preview)this.cache.delete(i)
    }
    const load=async(i:number)=>{
      const cached=this.cache.get(i)
      if(cached&&animated)return cached
      const m=await this.metadata(i,signal)
      signal.throwIfAborted()
      if(!Number.isFinite(this.depth))this.depth=m.depths_m[0]
      const field=await this.loader.load(m,this.depth,view,signal,autoplay,animated?undefined:(left)=>{
        this.show({left,weight:0},i)
      },(ready,total)=>{
        if(i===this.index)this.status(ready<total?'正在读取 '+ready+' / '+total+' 块':'',ready,total)
      })
      signal.throwIfAborted()
      if(animated){
        this.cache.set(i,field)
        while(this.cache.size>3)this.cache.delete(this.cache.keys().next().value!)
      }
      return field
    }
    const failed=(e:Error)=>{
      if(signal.aborted)return
      this.stop();this.cache.clear();this.loader.clear();this.status('')
      this.show(undefined,this.index,e.message)
    }
    const segment=async(i:number,prefetched?:Promise<Frame>)=>{
      this.index=i;this.status('正在读取温盐场…')
      const left=await load(i)
      signal.throwIfAborted()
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
      let last=performance.now(),fraction=0
      const tick=(now:number)=>{
        if(signal.aborted)return
        fraction+=Math.max(0,Math.min(now-last,100))*this.speed/1500;last=now
        if(fraction>=1)segment(i+1,next).catch(failed)
        else{
          this.show({left,right,weight:reason?0:fraction},i,reason)
          this.clock=requestAnimationFrame(tick)
        }
      }
      this.clock=requestAnimationFrame(tick)
    }
    segment(index).catch(failed)
  }
}
