import {longitude} from './world'
import {landLayer} from './atlas'
import {geography,isolines} from './cartography'
import type {MapSettings} from './cartography'
import type {Tile,Frame,Scene,Meta} from '../types'
import type {Scale} from '../palette'
import {tileKey} from './tiles'
export function cell(edges:number[],value:number,ascending:boolean) {
  if ((ascending && (value<edges[0] || value>=edges.at(-1)!)) ||
      (!ascending && (value>edges[0] || value<=edges.at(-1)!))) return -1;
  let left=0, right=edges.length-1;
  while(right-left>1) {
    const mid=(left+right)>>1;
    if (ascending ? value>=edges[mid] : value<=edges[mid]) left=mid; else right=mid;
  }
  return left;
}
export function column(meta:Meta,lon:number) {
  lon=longitude(lon)
  const edges=meta.longitude_edges;
  if(lon<edges[0])lon+=360;
  else if(lon>=edges.at(-1)!)lon-=360;
  return cell(edges,lon,true);
}

function frameTile(field:Frame,row:number,col:number){
  const f=field.factor;
  return field.tiles.get(tileKey(f,Math.floor(row/f),Math.floor(col/f)))
}
function fieldValue(weight:number,tile:Tile,next:Tile|null|undefined,col:number,row:number){
  const value=sample(tile,col,row);
  if(!weight)return value;
  if(!next || !Number.isFinite(value))return NaN;
  const end=sample(next,col,row);
  return Number.isFinite(end)?value+(end-value)*weight:NaN;
}
function sample(tile:Tile,col:number,row:number) {
  const x=Math.floor((col-tile.source_col_start)/tile.factor);
  const y=Math.floor((row-tile.source_row_start)/tile.factor);
  return tile.values[y*tile.width+x];
}

// A one-cell halo lets bilinear sampling cross 256-cell transfer boundaries.
// Invalidate the halo when a neighbour finishes loading, including dry cells.
const halos=new WeakMap<Tile,{adjacent:(Tile|undefined)[];values:Float32Array}>()
function padded(frame:Frame,t:Tile){
  const {width:w,height:h,block_col:col,block_row:row,factor:f}=t
  const count=Math.ceil(frame.metadata.width/(frame.metadata.block_size*f))
  const adjacent=Array.from({length:9},(_,i)=>frame.tiles.get(tileKey(f,row+Math.floor(i/3)-1,(col+i%3-1+count)%count)))
  const cached=halos.get(t)
  if(cached&&cached.adjacent.every((v,i)=>v===adjacent[i]))return cached.values
  const values=new Float32Array((w+2)*(h+2)).fill(NaN)
  for(let j=-1;j<=h;j++){
    const k=(j+1)*(w+2)
    if(j>=0&&j<h)values.set(t.values.subarray(j*w,j*w+w),k+1)
    for(let i=-1;i<=w;i+=j>=0&&j<h?w+1:1){
      const n=adjacent[(j<0?0:j===h?6:3)+(i<0?0:i===w?2:1)]
      if(n)values[k+i+1]=n.values[(j<0?n.height-1:j===h?0:j)*n.width+(i<0?n.width-1:i===w?0:i)]
    }
  }
  halos.set(t,{adjacent,values})
  return values
}
function spatial(data:Float32Array,stride:number,x:number,y:number,smooth:boolean){
  const v=data[(Math.floor(y)+1)*stride+Math.floor(x)+1]
  if(!smooth||!Number.isFinite(v))return v
  const a=Math.floor(x+.5),b=Math.floor(y+.5),k=b*stride+a
  const dx=x+.5-a,dy=y+.5-b
  const top=data[k]*(1-dx)+data[k+1]*dx,bottom=data[k+stride]*(1-dx)+data[k+stride+1]*dx
  const interpolated=top*(1-dy)+bottom*dy
  return Number.isFinite(interpolated)?interpolated:v
}

function pixelAxes(w:number,h:number,[west,south,east,north]:number[],meta:Meta){
  const key=[w,h,west,south,east,north,meta.grid_id].join('/');

  const position=(edges:number[],i:number,v:number)=>{
    if(i<0)return -1
    const offset=v-edges[i]
    return i+Math.min(.9995,Math.max(0,(offset-360*Math.round(offset/360))/(edges[i+1]-edges[i])))
  }
  const cols=Float32Array.from({length:w},(_,x)=>{
    const v=west+(x+.5)*(east-west)/w
    return position(meta.longitude_edges,column(meta,v),v)
  })
  const rows=Float32Array.from({length:h},(_,y)=>{
    const v=north-(y+.5)*(north-south)/h
    return position(meta.latitude_edges,cell(meta.latitude_edges,v,false),v)
  })
  function runs(indices:Float32Array,factor:number){
    const result=[];
    for(let start=0,end;start<indices.length;start=end){
      const span=meta.block_size*factor,block=Math.floor(indices[start]/span);
      end=start+1;
      while(end<indices.length && Math.floor(indices[end]/span)===block)end++;
      if(block>=0)result.push({start,end,block:block*factor});
    }
    return result;
  }
  const native={xRuns:runs(cols,1),yRuns:runs(rows,1)}
  const coarse={xRuns:runs(cols,3),yRuns:runs(rows,3)}
  return {key,cols,rows,runs:(factor:number)=>factor===3?coarse:native}

}


type Axes=ReturnType<typeof pixelAxes>
export function makeRenderer(surface:HTMLCanvasElement){
  const gl=surface.getContext('webgl2',{alpha:true,antialias:false,premultipliedAlpha:false,depth:false})!;
  if(!gl)return null;
  const program=gl.createProgram()!;
  function shader(type:number,source:string){
    const obj=gl.createShader(type)!;
    gl.shaderSource(obj,source);gl.compileShader(obj);
    if(!gl.getShaderParameter(obj,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(obj)??"Shader");
    gl.attachShader(program,obj);gl.deleteShader(obj);
  }
  shader(gl.VERTEX_SHADER,`#version 300 es
    void main(){
      vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
      gl_Position=vec4(p*2.-1.,0.,1.);
    }`);
  shader(gl.FRAGMENT_SHADER,`#version 300 es
    precision highp float;
    precision highp int;
    uniform bool smoothField;
    uniform highp sampler2D columns, rows;
    uniform highp usampler2D firstField, secondField;
    uniform highp sampler2D palette;
    uniform ivec2 origin;
    uniform int factor;
    uniform float fraction, low, high;
    out vec4 color;
    bool valid(uint t){return (t & 0x7f800000u)!=0x7f800000u;}
    float readValue(highp usampler2D field, vec2 pos){
      uint base=texelFetch(field,ivec2(floor(pos))+1,0).r;
      if(!valid(base)) discard;
      if(smoothField){
        vec2 p=pos+.5;
        ivec2 s=ivec2(floor(p));
        uint a=texelFetch(field,s,0).r,b=texelFetch(field,s+ivec2(1,0),0).r;
        uint c=texelFetch(field,s+ivec2(0,1),0).r,d=texelFetch(field,s+1,0).r;
        if(valid(a)&&valid(b)&&valid(c)&&valid(d)){
          vec2 q=fract(p);
          return mix(mix(uintBitsToFloat(a),uintBitsToFloat(b),q.x),mix(uintBitsToFloat(c),uintBitsToFloat(d),q.x),q.y);
        }
      }
      return uintBitsToFloat(base);
    }
    void main(){
      ivec2 pixel=ivec2(gl_FragCoord.xy);
      int y=textureSize(rows,0).x-1-pixel.y;
      vec2 source=vec2(texelFetch(columns,ivec2(pixel.x,0),0).r,
                       texelFetch(rows,ivec2(y,0),0).r);
      vec2 coord=(source-vec2(origin))/float(factor);
      float v=readValue(firstField,coord);
      if(fraction>0.)v=mix(v,readValue(secondField,coord),fraction);
      int n=textureSize(palette,0).x;
      int bin=min(n-1,int(clamp((v-low)/(high-low),0.,1.)*float(n)));
      color=texelFetch(palette,ivec2(bin,0),0);
    }`);
  gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program)??"WebGL");
  gl.useProgram(program);
  const uniform=(name:string)=>gl.getUniformLocation(program,name);
  const u=Object.fromEntries(['smoothField','origin','factor','fraction','low','high'].map(k=>[k,uniform(k)]));
  ['columns','rows','palette','firstField','secondField'].forEach((k,i)=>gl.uniform1i(uniform(k),i));
  gl.disable(gl.DITHER);
  const max=gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const textures=new Map<Float32Array,WebGLTexture>();
  let lastAxes:Axes|undefined,lastPalette:Uint8ClampedArray|undefined;
  function bind(unit:number,handle:WebGLTexture){
    gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,handle);
  }
  function texture(unit:number){
    const handle=gl.createTexture()!;
    bind(unit,handle);
    for(const filter of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])
      gl.texParameteri(gl.TEXTURE_2D,filter,gl.NEAREST);
    return handle;
  }
  const axisTextures=[texture(0),texture(1)], palette=texture(2);
  function field(unit:number,tile:Tile,frame:Frame){
    const data=padded(frame,tile)
    visible.add(data)
    if(textures.has(data))bind(unit,textures.get(data)!)
    else{
      textures.set(data,texture(unit))
      gl.texImage2D(gl.TEXTURE_2D,0,gl.R32UI,tile.width+2,tile.height+2,0,gl.RED_INTEGER,gl.UNSIGNED_INT,new Uint32Array(data.buffer))
    }
    return textures.get(data)!
  }
  const visible=new Set<Float32Array>()
  return (w:number,h:number,lookup:Axes,blend:Scene,{minimum,maximum,colorTable}:Scale,smooth:boolean)=>{
    if(gl.isContextLost() || Math.max(w,h)>max || Math.fround(minimum)>=Math.fround(maximum))return false;
    if(surface.width!==w || surface.height!==h){surface.width=w;surface.height=h;}
    gl.viewport(0,0,w,h);
    gl.disable(gl.SCISSOR_TEST);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    if(lastAxes!==lookup){
      [lookup.cols,lookup.rows].forEach((indices,i)=>{
        bind(i,axisTextures[i]);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.R32F,indices.length,1,0,gl.RED,gl.FLOAT,indices);
      });
      lastAxes=lookup;
    }
    if(lastPalette!==colorTable){
      bind(2,palette);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,colorTable.length/4,1,0,gl.RGBA,gl.UNSIGNED_BYTE,colorTable);
      lastPalette=colorTable;
    }
    visible.clear();gl.uniform1i(u.smoothField,Number(smooth));
    gl.uniform1f(u.low,minimum);gl.uniform1f(u.high,maximum);
    gl.uniform1f(u.fraction,blend?.weight||0);
    gl.enable(gl.SCISSOR_TEST);
    const {xRuns,yRuns}=lookup.runs(blend.left.factor)
    for(const y of yRuns)for(const x of xRuns){
      const a=frameTile(blend.left,y.block,x.block);
      const b=blend?.weight?frameTile(blend.right!,y.block,x.block):a;
      if(!a||!b||a.factor!==b.factor)continue;

      const first=field(3,a,blend.left)
      if(blend.weight)field(4,b,blend.right!)
      else bind(4,first)
      gl.uniform2i(u.origin,a.source_col_start,a.source_row_start);
      gl.uniform1i(u.factor,a.factor);
      gl.scissor(x.start,h-y.end,x.end-x.start,y.end-y.start);
      gl.drawArrays(gl.TRIANGLES,0,3);
    }
    for(const [tile,handle] of textures)if(!visible.has(tile)){
      gl.deleteTexture(handle);textures.delete(tile);
    }
    return gl.getError()===gl.NO_ERROR;
  };
}

let imageBuffer:ImageData
function paintCPU(ctx:CanvasRenderingContext2D,w:number,h:number,lookup:Axes,blend:Scene,{minimum,maximum,colorTable}:Scale,smooth:boolean){
  if(!imageBuffer || imageBuffer.width!==w || imageBuffer.height!==h)
    imageBuffer=ctx.createImageData(w,h);
  const pixels=new Uint32Array(imageBuffer.data.buffer), colors=new Uint32Array(colorTable.buffer);
  pixels.fill(0);
  const {xRuns,yRuns}=lookup.runs(blend.left.factor)
  for(const y of yRuns)for(const x of xRuns){
    const tile=frameTile(blend.left,y.block,x.block);
    if(!tile)continue;
    const next=blend?.weight?frameTile(blend.right!,y.block,x.block):null;
    if(blend.weight&&(!next||next.factor!==tile.factor))continue
    const a=padded(blend.left,tile),b=next&&padded(blend.right!,next)
    for(let j=y.start;j<y.end;j++)for(let i=x.start;i<x.end;i++){
      const u=(lookup.cols[i]-tile.source_col_start)/tile.factor,vv=(lookup.rows[j]-tile.source_row_start)/tile.factor
      let v=spatial(a,tile.width+2,u,vv,smooth)
      if(b)v+=(spatial(b,tile.width+2,u,vv,smooth)-v)*blend.weight
      if(Number.isFinite(v)){
        const bin=Math.floor((v-minimum)/(maximum-minimum)*colors.length);
        pixels[j*w+i]=colors[Math.max(0,Math.min(colors.length-1,bin))];
      }
    }
  }
  ctx.putImageData(imageBuffer,0,0);
}


export function probe({left,right,weight}:Scene,coord:number[]){
  const m=left.metadata,c=column(m,coord[0]),r=cell(m.latitude_edges,coord[1],false)
  if(c<0||r<0)return null
  const row=Math.floor(r/m.block_size),col=Math.floor(c/m.block_size)
  const tile=frameTile(left,row,col)
  if(!tile)return null
  const f=tile.factor,x=c-c%f,y=r-r%f
  const next=right&&frameTile(right,row,col)
  return {value:fieldValue(weight,tile,next?.factor===f?next:null,c,r),
    box:[m.longitude_edges[x],m.latitude_edges[Math.min(y+f,m.height)],m.longitude_edges[Math.min(x+f,m.width)],m.latitude_edges[y]]}
}

export function renderer(surface:HTMLCanvasElement,canvas:HTMLCanvasElement,overlay:HTMLCanvasElement,invalidate:()=>void){
  const ctx=canvas.getContext('2d')!,top=overlay.getContext('2d')!
  const curves=document.querySelector<HTMLCanvasElement>("#curves")!.getContext("2d")!
  let lastCurves=""
  let gpu:ReturnType<typeof makeRenderer>=null,axes:Axes|undefined,last=''
  function enable(){
    try{gpu=makeRenderer(surface)}catch(e){console.warn('WebGL2 初始化失败，使用 Canvas 2D',e)}
  }
  enable()
  surface.addEventListener('webglcontextlost',e=>{e.preventDefault();gpu=null;invalidate()})
  surface.addEventListener('webglcontextrestored',()=>{enable();invalidate()})
  return (scene:Scene|undefined,scale:Scale,settings:MapSettings,[w,h]:number[],extent:number[])=>{
    if(!w||!h)return
    for(const c of [canvas,overlay,curves.canvas])if(c.width!==w||c.height!==h){c.width=w;c.height=h}
    const [west,,east,north]=extent,res=(east-west)/w
    const overlayKey=[w,h,...extent,settings.lines,settings.names,settings.right,settings.left,settings.bottom,document.documentElement.className].join('/')
    if(last!==overlayKey){
      top.clearRect(0,0,w,h)
      for(let world=Math.floor((west+180)/360);world<=Math.floor((east+180)/360);world++){
        landLayer(top,west-360*world,north,res)
      }
      geography(top,west,north,res,settings)
      last=overlayKey
    }
    if(!scene){
      surface.hidden=true
      ctx.clearRect(0,0,w,h)
      curves.clearRect(0,0,w,h)
      lastCurves=''
      return
    }
    const meta=scene.left.metadata
    const key=[w,h,...extent,meta.grid_id].join('/')
    if(axes?.key!==key)axes=pixelAxes(w,h,extent,meta)
    const accelerated=gpu?.(w,h,axes,scene,scale,settings.smooth)??false
    surface.hidden=!accelerated;canvas.hidden=accelerated
    if(!accelerated)paintCPU(ctx,w,h,axes,scene,scale,settings.smooth)
    // Contours are recomputed on the settled view. Keep the vector land mask
    // locked to the field even during animated zoom and between depth requests.
    if(settings.moving){
      if(lastCurves)curves.clearRect(0,0,w,h)
      lastCurves=''
      return
    }
    const curveKey=[overlayKey,meta.dataset_id,meta.version,meta.selected_time,meta.forecast_id,scene.left.depthIndex,
      scene.left.factor,scene.left.tiles.size,settings.contours,Math.round(scene.weight*9),scale.minimum,scale.maximum].join('/')
    if(lastCurves!==curveKey){
      curves.clearRect(0,0,w,h)
      if(settings.contours&&scene.left.depthIndex>=0){
        // A contour pass can visit >50,000 cells. Index the tiles once, outside that loop.
        const span=meta.block_size*scene.left.factor,cols=Math.ceil(meta.width/span)
        const table=(frame:Frame)=>{
          const tiles:Tile[]=[]
          for(const tile of frame.tiles.values())tiles[tile.block_row*cols+tile.block_col]=tile
          return tiles
        }
        const left=table(scene.left),right=scene.right&&table(scene.right)
        isolines(curves,west,north,res,scene.left,scale,settings,(c,r)=>{
          const i=Math.floor(r/span)*cols+Math.floor(c/span)
          return left[i]?fieldValue(scene.weight,left[i],right?.[i],c,r):NaN
        })
      }
      lastCurves=curveKey
    }
  }
}
