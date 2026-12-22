// Only ?demo=1 enters this transport. All seed dates are relative to a frozen UTC day.
import {land} from '../map/atlas'
import {utcDay} from '../types'
import type {Batch,Block,Dataset,Provider,Series} from '../types'

const origin=Date.parse(utcDay()), day=(i:number)=>utcDay(new Date(origin+86400000*i))
const instant=(i:number)=>day(i)+'T00:00:00Z'
const list=<T>(n:number,fn:(i:number)=>T)=>Array.from({length:n},(_,i)=>fn(i))
const datasets:Dataset[]=[{variable:'thetao',dataset_id:'global-temperature'},{variable:'so',dataset_id:'global-salinity'}]
const methods={copernicus:'operational',algorithm:'damped_trend',model:'zlb-v1'}
const providers=Object.keys(methods) as Provider[]
const times=list(8,i=>instant(i-7)), depths=[.494025,25.211407,75.0,186.125595,540.0,1245.291016]
const batches=datasets.flatMap(ds=>[0,-3].flatMap(offset=>providers.map(provider=>{
  const forecast_id=ds.variable+'-'+provider+offset
  const times=list(7,i=>instant(i+offset+1))
  return {...ds,provider,forecast_id,method:ds.variable==='so'&&provider==='algorithm'?'recent_change':methods[provider],
    batch_date:day(offset),run_time:null,times,versions:Object.fromEntries(times.map(t=>[t,forecast_id+t]))}
})))
const W=4320,H=2041
const xs=list(W+1,i=>(i-.5)/12-180), ys=list(H+1,i=>Math.min(90,90-(i-.5)/12))
// Deterministic warped waves, with phase shared across days and spatial scales.
const {sin,cos,exp,abs}=Math
function field(x:number,y:number,d:number,depth:number,salt:boolean,provider?:Provider){
  const phase=d*.31, lon=x*Math.PI/180
  const warp=y+3.9*sin(lon*5+y*.086-phase*.31)+2.8*cos(lon*3-y*.22)+1.2*sin(lon*16+y*.35-phase*.5)
  const curl=lon*21+warp*.17+1.4*sin(warp*.45-lon*8+phase*.7)
  const streak=sin(curl-phase)+.53*sin(2.5*warp+3*sin(curl*.6)+lon*42-phase)
    +.25*cos(4.3*warp+lon*127+3*sin(curl)-phase*2)+.12*sin(10*warp+lon*239+phase)
  const gyre=sin(lon*3+warp*.09)+.65*cos(lon*7-warp*.14+phase*.5)
  const bias=provider?({copernicus:.25,model:.1,algorithm:.46}[provider])*sin(phase*2+lon+providers.indexOf(provider)):0
  // Local, moving eddy pairs distort the boundary current fronts.
  const bell=(v:number)=>exp(-v*v)
  const pacific=x>105&&x<180&&y>5&&y<52,atlantic=x> -85&&x< -25&&y>20&&y<58
  let front=0,eddy=0
  if(pacific||atlantic||(x> -25&&x<15&&y> -12&&y<14)){
    const u=pacific?x-123:atlantic?x+80:x+10
    const jet=pacific?26+11*Math.tanh(u/13):atlantic?30+12*Math.tanh(u/19):3-u*.15
    const a=u+phase*.36,b=y-jet
    // Overlap vortices with smoothly decaying influence at their boundaries.
    let along=a,cross=b,shear=0
    const cell=Math.floor(a/7)
    for(let j=cell-1;j<=cell+1;j++){
      const center=j*7+3.5,dx=a-center,dy=b-2.5*sin(.9*center)
      const size=1.95+.44*cos(.55*center)
      const radius=(dx*dx+dy*dy)/(size*size)
      const swirl=exp(-radius*.58)*(5.7+.6*sin(center*2.1+phase))
      const s=sin(swirl),c=cos(swirl)-1
      along+=dx*c-dy*s;cross+=dx*s+dy*c
      shear+=2.1*cos(center*.44)*exp(-radius)
    }
    cross+=1.3*sin(along*.88+phase*.32)+.45*sin(along*2)
    front=bell((u-17)/20)*bell(b/8)*(2.1-4.9*Math.tanh(cross/1.35))
    eddy=shear+.62*sin(3*cross+1.8*along)*bell(b/6)+.38*cos(2*cross+3*along+phase)
    const fade=Math.min(1,pacific?(x-105)/6:atlantic?(x+85)/6:(x+25)/7,pacific?(180-x)/6:atlantic?(-25-x)/6:(15-x)/6,
      pacific?(y-5)/6:atlantic?(y-20)/6:(y+12)/6,pacific?(52-y)/6:atlantic?(58-y)/6:(14-y)/6)
    front*=fade;eddy*=fade
  }
  const cold=4.8*bell((y+1.2+sin(lon*13+phase*.3))/3.3)*bell((x+102)/35)
  const mix=[1,.93,.76,.48,.2,.07][depth]
  if(salt){
    const belts=2.5*bell((abs(warp)-25)/14)-1.15*bell(warp/8)-2.7*bell((abs(warp)-75)/18)
    return 34.7+mix*(belts+.68*gyre+.2*streak+bias*.42+.15*front+.22*eddy)+[0,.08,.28,-.18,-.48,-.08][depth]
  }
  const warm=Math.max(0,cos(Math.min(1,abs(warp)/78)*Math.PI/2))**1.65
  const temp=-1.1+30.3*warm+1.55*gyre+streak*(.52+.42*warm)+bias+front+eddy-cold
  return Math.max(-1.9,mix*temp+(1-mix)*(1.6+warm*.7))
}

export function demoProfile(x:number,y:number,time:string,salt:boolean,provider?:Provider){
  const d=(Date.parse(time)-origin)/86400000
  const c=(Math.round((x+180)*12)+W)%W,r=Math.round((90-y)*12)
  return depths.map((_,i)=>r<0||r>=H||land()[r*W+c]?null:Math.fround(field(c/12-180,90-r/12,d,i,salt,provider)))
}

const weights=ys.slice(0,-1).map((v,i)=>sin(v*Math.PI/180)-sin(ys[i+1]*Math.PI/180))
function blockData(params:URLSearchParams,batch?:Batch){
  const f=+params.get('factor')!,x0=+params.get('col')!*256*f,y0=+params.get('row')!*256*f
  const w=Math.min(256,Math.ceil((W-x0)/f)),h=Math.min(256,Math.ceil((H-y0)/f))
  const data=new Float32Array(w*h),isLand=land()
  const d=(Date.parse(params.get('time')!)-origin)/86400000,depth=+params.get('depth_index')!,salt=params.get('variable')==='so'
  for(let j=0;j<h;j++)for(let i=0;i<w;i++){
    const x=x0+i*f,y=y0+j*f
    // Integrate the synthetic cell at its wet area centroid. Dry cells remain NaN.
    let sx=0,sy=0,area=0
    for(let r=y;r<Math.min(H,y+f);r++)for(let c=x;c<Math.min(W,x+f);c++){
      if(isLand[r*W+c])continue
      sx+=c*weights[r];sy+=r*weights[r];area+=weights[r]
    }
    data[j*w+i]=area?field(sx/area/12-180,90-sy/area/12,d,depth,salt,batch?.provider):NaN
  }
  return new Response(data.buffer,{headers:{'Content-Type':'application/octet-stream'}})
}
function manifest(params:URLSearchParams){
  const [west,south,east,north]=params.get('bbox')!.split(',').map(Number)
  const prev=Number(params.get('previous_scale')),scale=Number(params.get('degrees_per_pixel'))
  const factor=scale<(prev?(prev<1/6?11/60:.15):1/6)?1:3
  function tiles(f:number){
    const blocks:Block[]=[]
    for(let y=0;y<H;y+=256*f)for(let x=0;x<W;x+=256*f){
      const sw=Math.min(W-x,256*f),sh=Math.min(H-y,256*f)
      if(xs[x]>east||xs[x+sw]<west||ys[y]<south||ys[y+sh]>north)continue
      const row=y/(256*f),col=x/(256*f)
      blocks.push({block_row:row,block_col:col,source_row_start:y,source_col_start:x,source_width:sw,source_height:sh,
        width:Math.ceil(sw/f),height:Math.ceil(sh/f),bbox:[xs[x],ys[y+sh],xs[x+sw],ys[y]],
        url:'/api/v1/field/block?'+params+'&factor='+f+'&row='+row+'&col='+col})
    }
    return blocks
  }
  let blocks=tiles(factor)
  const preview=factor===1&&params.has('max_native_blocks')&&blocks.length>Number(params.get('max_native_blocks'))
  if(preview)blocks=tiles(3)
  return {blocks,scale_factor:factor,factor:preview?3:factor,depth_m:depths[Number(params.get('depth_index'))],
    aggregation:preview||factor===3?'area_weighted_mean':'native'}
}
function series(p:URLSearchParams,ds:Dataset,units:string,batch?:Batch):Series{
  const z=Number(p.get('depth_m')),k=depths.indexOf(z),base=(Date.parse(p.get('base_date')!)-origin)/86400000
  const c=(Math.round((Number(p.get('longitude'))+180)*12)+W)%W,r=Math.round((90-Number(p.get('latitude')))*12)
  const x=c/12-180,y=90-r/12
  const value=(d:number,b?:Batch)=>r>=H||land()[r*W+c]?null:field(x,y,d,k,ds.variable==='so',b?.provider)
  const available=batches.filter(b=>b.variable===ds.variable&&b.batch_date<=day(base))
  const lines=available.filter((b,i)=>available.findIndex(other=>other.provider===b.provider)===i)
  const data:Series={...ds,units,depth_m:z,cell:{center:[x,y],bbox:[xs[c],ys[r+1],xs[c+1],ys[r]],factor:1},
    baseline:{date:day(base),value:value(base)},history:{dates:list(7,i=>day(base-7+i)),values:list(7,i=>value(base-7+i))},
    forecast:{dates:list(7,i=>day(base+1+i)),series:lines.map(b=>({...b,values:list(7,i=>b.times.includes(instant(base+1+i))?value(base+1+i,b):null)}))}}
  if(batch){
    const rows=batch.times.map(time=>{
      const d=(Date.parse(time)-origin)/86400000,prediction=value(d,batch),reference=d<=0?value(d):null
      return {time,version:batch.versions[time],units,prediction,reference,on_time:true,available_at:batch.batch_date+'T12:00:00Z',
        error:prediction===null||reference===null?null:prediction-reference}
    })
    const errors=rows.flatMap(r=>r.error===null?[]:[r.error]), count=errors.length
    data.comparison={...batch,rows,count,units:count?units:null,mae:count?errors.reduce((a,v)=>a+abs(v),0)/count:null,
      rmse:count?Math.sqrt(errors.reduce((a,v)=>a+v*v,0)/count):null}
  }
  return data
}
export async function simulate(url:string,signal?:AbortSignal|null){
  signal?.throwIfAborted()
  const {pathname,searchParams:p}=new URL(url,'http://localhost')
  const json=(data:unknown)=>Response.json({code:0,data,message:'Success'},{headers:{ETag:'demo'}})
  const ds=datasets.find(s=>pathname.includes(s.dataset_id)||p.get('dataset_id')===s.dataset_id)??datasets[0]
  const b=batches.find(b=>b.forecast_id===p.get('forecast_id')), units=ds.variable==='so'?'1e-3':'degrees_C'
  if(pathname.endsWith('/forecasts'))return json(batches)
  if(pathname.endsWith('/metadata')){
    const time=p.get('time')??b?.times[0]??times.at(-1)!
    const grid=p.get('include_grid')==='false'?{}:{longitude_edges:xs,latitude_edges:ys}
    return json({...ds,...b,...grid,version:b?.versions[time]??'source'+time,units,times:b?.times??times,selected_time:time,
      data_type:b?'forecast':'source',depths_m:depths,grid_id:'demo',width:W,height:H,block_size:256,available_factors:[1,3]})
  }
  if(pathname.endsWith('/field'))return json(manifest(p))
  if(pathname.endsWith('/block')){
    // Yield between batches so moving the map can interrupt the preview.
    if(p.get('col')==='0')await new Promise(resolve=>setTimeout(resolve,0))
    signal?.throwIfAborted()
    return blockData(p,b)
  }
  if(pathname.endsWith('/timeseries'))return json(series(p,ds,units,b))
  return json(datasets)
}
