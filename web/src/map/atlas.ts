import topology from 'world-atlas/countries-50m.json'
import {feature,mesh} from 'topojson-client'
import type {Topology,GeometryObject} from 'topojson-specification'

// Keep the same unwrapped rings for the display, pointer tests and synthetic mask.
const atlas=topology as unknown as Topology
let shape:Path2D,borders:Path2D
function trace(path:Path2D,ring:number[][],closed:boolean){
  let last=ring[0][0],lo=last,hi=last
  const points=ring.map(([lng,lat])=>{
    const x=lng+360*Math.round((last-lng)/360)
    last=x;lo=Math.min(lo,x);hi=Math.max(hi,x)
    return [x,lat]
  })
  if(closed&&Math.abs(last-points[0][0])>180)points.push([last,-90],[points[0][0],-90])
  for(let shift=Math.ceil((-180-hi)/360);shift<=Math.floor((180-lo)/360);shift++){
    points.forEach(([x,y],i)=>i?path.lineTo(x+360*shift,y):path.moveTo(x+360*shift,y))
    if(closed)path.closePath()
  }
}
export function coast(){
  if(shape)return shape
  shape=new Path2D()
  const geo=feature(atlas,atlas.objects.land)
  for(const f of geo.type==='FeatureCollection'?geo.features:[geo]){
    const g=f.geometry
    const polys=g.type==='MultiPolygon'?g.coordinates:g.type==='Polygon'?[g.coordinates]:[]
    for(const polygon of polys)for(const ring of polygon)trace(shape,ring,true)
  }
  return shape
}
let hit:CanvasRenderingContext2D
export function onLand([x,y]:number[]){
  hit??=document.createElement('canvas').getContext('2d')!
  return hit.isPointInPath(coast(),x,y,'evenodd')
}
export function landLayer(ctx:CanvasRenderingContext2D,west:number,north:number,res:number){
  const css=getComputedStyle(document.documentElement)
  ctx.save()
  ctx.scale(1/res,-1/res);ctx.translate(-west,-north)
  ctx.beginPath();ctx.rect(-180,-90,360,180);ctx.clip()
  const fill=ctx.createLinearGradient(0,85,0,-65)
  fill.addColorStop(0,css.getPropertyValue('--land-inner'))
  fill.addColorStop(.6,css.getPropertyValue('--land-fill'))
  fill.addColorStop(1,css.getPropertyValue('--land-inner'))
  ctx.fillStyle=fill;ctx.fill(coast(),'evenodd')
  const zoom=Math.log2(360/(256*res))
  ctx.lineJoin='round'
  if(zoom>=2.5){
    if(!borders){
      borders=new Path2D()
      for(const line of mesh(atlas,atlas.objects.countries as GeometryObject<{}>,(a,b)=>a!==b).coordinates)trace(borders,line,false)
    }
    ctx.strokeStyle=css.getPropertyValue('--land-border')
    ctx.globalAlpha=Math.min(1,(zoom-2.5)*1.6)
    ctx.lineWidth=res;ctx.stroke(borders);ctx.globalAlpha=1
  }
  ctx.strokeStyle=css.getPropertyValue('--coast-stroke')
  ctx.lineWidth=res;ctx.stroke(coast())
  ctx.restore()
}

// Rasterize the demo mask once. Also used for contour label clearance.
const W=4320,H=2041
let mask:Uint8Array|undefined
export function land(){
  if(mask)return mask
  const canvas=document.createElement('canvas')
  canvas.width=W;canvas.height=H
  const ctx=canvas.getContext('2d')!
  ctx.setTransform(12,0,0,-12,2160.5,1080.5)
  ctx.fill(coast(),'evenodd')
  const pixels=ctx.getImageData(0,0,W,H).data
  mask=new Uint8Array(W*H)
  for(let i=0;i<mask.length;i++)mask[i]=pixels[4*i+3]>127?1:0
  return mask
}
