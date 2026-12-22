import * as api from '../api'
import {matchDepth} from '../types'
import type {Block,Meta,Frame,Tile} from '../types'

export const tileKey=(f:number,row:number,col:number)=>f+'/'+row+'/'+col
function decodeBlock(block:Block,buffer:ArrayBuffer,factor:number):Tile{
  if(buffer.byteLength!==block.width*block.height*4)throw Error('数值块长度错误');
  const values=new Float32Array(buffer);
  if(new Uint8Array(new Uint16Array([1]).buffer)[0]!==1){
    const data=new DataView(buffer);
    for(let i=0;i<values.length;i++)values[i]=data.getFloat32(i*4,true);
  }
  return {...block,factor,values};
}


export interface Viewport {extent:number[]; resolution:number; center:number[]}
export class TileLoader {
  private previousScale?:number
  private scaleFactor?:number
  private cache=new Map<string,Tile>()
  private cacheId=''
  // Frames already on screen keep their tiles until a replacement is ready.
  clear(){this.cache=new Map();this.cacheId=''}
  async load(m:Meta,depth:number,view:Viewport,signal:AbortSignal,preview:boolean,progress?:(frame:Frame)=>void,frameProgress?:(ready:number,total:number)=>void){
    const depthIndex=matchDepth(m.depths_m,depth)
    const frame:Frame={metadata:m,depthIndex,factor:1,tiles:new Map(),preview:false}
    const [w,s,e,n]=view.extent
    const bbox=[Math.max(-180,w),Math.max(-90,s),Math.min(180,e),Math.min(90,n)]
    if(depthIndex<0||bbox[0]>=bbox[2]||bbox[1]>=bbox[3])return frame
    const params=new URLSearchParams({dataset_id:m.dataset_id,version:m.version,variable:m.variable,
      time:m.selected_time,depth_index:String(depthIndex),degrees_per_pixel:String(view.resolution),bbox:bbox.join(',')})
    if(m.forecast_id)params.set('forecast_id',m.forecast_id)
    if(this.previousScale!==undefined)params.set('previous_scale',String(this.previousScale))
    if(preview)params.set('max_native_blocks','32')
    const {blocks,factor,scale_factor}=await api.manifest(params,signal)
    signal.throwIfAborted()
    if(this.scaleFactor!==scale_factor){this.previousScale=view.resolution;this.scaleFactor=scale_factor}
    frame.factor=factor;frame.preview=factor!==scale_factor
    frame.blockCount=blocks.length
    const slice=[m.dataset_id,m.forecast_id,m.version,m.selected_time,depthIndex].join('/')
    if(progress){
      if(this.cacheId!==slice){this.clear();this.cacheId=slice}
      frame.tiles=this.cache
    }
    const key=(b:Block)=>tileKey(factor,b.block_row,b.block_col)
    const [cx,cy]=view.center
    function distance({bbox:[w,s,e,n]}:Block){return Math.hypot(Math.max(w-cx,0,cx-e),Math.max(s-cy,0,cy-n))}
    const missing=blocks.filter(b=>!frame.tiles.has(key(b))).sort((a,b)=>distance(a)-distance(b))
    let cursor=0,ready=blocks.length-missing.length
    frame.ready=ready
    progress?.(frame)
    frameProgress?.(ready,blocks.length)
    async function worker(){
      while(cursor<missing.length){
        const b=missing[cursor++],data=await api.binary(b.url,signal)
        signal.throwIfAborted()
        frame.tiles.set(key(b),decodeBlock(b,data,factor))
        frame.bytes=(frame.bytes??0)+data.byteLength
        frame.ready=ready+1
        progress?.(frame)
        frameProgress?.(++ready,blocks.length)
      }
    }
    await Promise.all(Array.from({length:Math.min(4,missing.length)},worker))
    signal.throwIfAborted()
    if(progress){
      const visible=new Set(blocks.map(key))
      let size=Array.from(this.cache.values()).reduce((v,b)=>v+b.values.byteLength,0)
      for(const [k,tile] of this.cache){
        if(size<=48*1024*1024)break
        if(!visible.has(k)){this.cache.delete(k);size-=tile.values.byteLength}
      }
    }
    return frame
  }
}
