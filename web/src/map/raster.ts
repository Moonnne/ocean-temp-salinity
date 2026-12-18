import type {Tile,Frame,Scene,Meta} from '../types'
import type {Scale} from '../palette'
import {tileKey} from './tiles'
function cell(edges:number[],value:number,ascending:boolean) {
  if ((ascending && (value<edges[0] || value>=edges.at(-1)!)) ||
      (!ascending && (value>edges[0] || value<=edges.at(-1)!))) return -1;
  let left=0, right=edges.length-1;
  while(right-left>1) {
    const mid=(left+right)>>1;
    if (ascending ? value>=edges[mid] : value<=edges[mid]) left=mid; else right=mid;
  }
  return left;
}
function column(meta:Meta,lon:number) {
  if (lon < -180 || lon > 180) return -1;
  const edges=meta.longitude_edges;
  if(lon<edges[0])lon+=360;
  else if(lon>=edges.at(-1)!)lon-=360;
  return cell(edges,lon,true);
}

function frameTile(field:Frame,row:number,col:number){
  const f=field.factor;
  const at=(n:number)=>field.tiles.get(tileKey(n,Math.floor(row/n),Math.floor(col/n)))
  return at(f)??at(f===1?3:1)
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

function pixelAxes(w:number,h:number,[west,south,east,north]:number[],meta:Meta){
  const key=[w,h,west,south,east,north,meta.version].join('/');
  
  const cols=Int32Array.from({length:w},(_,x)=>column(meta,west+(x+.5)*(east-west)/w));
  const rows=Int32Array.from({length:h},(_,y)=>cell(meta.latitude_edges,north-(y+.5)*(north-south)/h,false));
  function runs(indices:Int32Array){
    const result=[];
    for(let start=0,end;start<indices.length;start=end){
      const block=Math.floor(indices[start]/meta.block_size);
      end=start+1;
      while(end<indices.length && Math.floor(indices[end]/meta.block_size)===block)end++;
      if(block>=0)result.push({start,end,block});
    }
    return result;
  }
  return {key,cols,rows,xRuns:runs(cols),yRuns:runs(rows)};
  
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
    uniform highp isampler2D columns, rows;
    uniform highp usampler2D firstField, secondField;
    uniform highp sampler2D palette;
    uniform ivec2 origin;
    uniform int factor;
    uniform float fraction, low, high;
    out vec4 color;
    void main(){
      ivec2 pixel=ivec2(gl_FragCoord.xy);
      int y=textureSize(rows,0).x-1-pixel.y;
      ivec2 source=ivec2(texelFetch(columns,ivec2(pixel.x,0),0).r,
                          texelFetch(rows,ivec2(y,0),0).r);
      ivec2 coord=(source-origin)/factor;
      // Preserve NaN masks even on GPUs that canonicalize floating texture samples.
      uint bits=texelFetch(firstField,coord,0).r;
      if((bits & 0x7f800000u)==0x7f800000u)discard;
      float v=uintBitsToFloat(bits);
      if(fraction>0.){
        uint other=texelFetch(secondField,coord,0).r;
        if((other & 0x7f800000u)==0x7f800000u)discard;
        v=mix(v,uintBitsToFloat(other),fraction);
      }
      int n=textureSize(palette,0).x;
      int bin=min(n-1,int(clamp((v-low)/(high-low),0.,1.)*float(n)));
      color=texelFetch(palette,ivec2(bin,0),0);
    }`);
  gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program)??"WebGL");
  gl.useProgram(program);
  const uniform=(name:string)=>gl.getUniformLocation(program,name);
  const u=Object.fromEntries(['origin','factor','fraction','low','high'].map(k=>[k,uniform(k)]));
  ['columns','rows','palette','firstField','secondField'].forEach((k,i)=>gl.uniform1i(uniform(k),i));
  gl.disable(gl.DITHER);
  const max=gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const textures=new Map<Tile,WebGLTexture>();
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
  function field(unit:number,tile:Tile){
    if(textures.has(tile))bind(unit,textures.get(tile)!);
    else{
      textures.set(tile,texture(unit));
      const bits=new Uint32Array(tile.values.buffer,tile.values.byteOffset,tile.values.length);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.R32UI,tile.width,tile.height,0,gl.RED_INTEGER,gl.UNSIGNED_INT,bits);
    }
  }
  return (w:number,h:number,lookup:Axes,blend:Scene,{minimum,maximum,colorTable}:Scale)=>{
    if(gl.isContextLost() || Math.max(w,h)>max || Math.fround(minimum)>=Math.fround(maximum))return false;
    if(surface.width!==w || surface.height!==h){surface.width=w;surface.height=h;}
    gl.viewport(0,0,w,h);
    gl.disable(gl.SCISSOR_TEST);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    if(lastAxes!==lookup){
      [lookup.cols,lookup.rows].forEach((indices,i)=>{
        bind(i,axisTextures[i]);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.R32I,indices.length,1,0,gl.RED_INTEGER,gl.INT,indices);
      });
      lastAxes=lookup;
    }
    if(lastPalette!==colorTable){
      bind(2,palette);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,colorTable.length/4,1,0,gl.RGBA,gl.UNSIGNED_BYTE,colorTable);
      lastPalette=colorTable;
    }
    const visible=new Set();
    gl.uniform1f(u.low,minimum);gl.uniform1f(u.high,maximum);
    gl.uniform1f(u.fraction,blend?.weight||0);
    gl.enable(gl.SCISSOR_TEST);
    for(const y of lookup.yRuns)for(const x of lookup.xRuns){
      const a=frameTile(blend.left,y.block,x.block);
      const b=blend?.weight?frameTile(blend.right!,y.block,x.block):a;
      if(!a||!b||a.factor!==b.factor)continue;
      visible.add(a);visible.add(b);
      field(3,a);field(4,b);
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
function paintCPU(ctx:CanvasRenderingContext2D,w:number,h:number,lookup:Axes,blend:Scene,{minimum,maximum,colorTable}:Scale){
  if(!imageBuffer || imageBuffer.width!==w || imageBuffer.height!==h)
    imageBuffer=ctx.createImageData(w,h);
  const pixels=new Uint32Array(imageBuffer.data.buffer), colors=new Uint32Array(colorTable.buffer);
  pixels.fill(0);
  for(const y of lookup.yRuns)for(const x of lookup.xRuns){
    const tile=frameTile(blend.left,y.block,x.block);
    if(!tile)continue;
    const next=blend?.weight?frameTile(blend.right!,y.block,x.block):null;
    for(let j=y.start;j<y.end;j++)for(let i=x.start;i<x.end;i++){
      const v=fieldValue(blend.weight,tile,next,lookup.cols[i],lookup.rows[j]);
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
  return {factor:f,value:fieldValue(weight,tile,right&&frameTile(right,row,col),c,r),
    box:[m.longitude_edges[x],m.latitude_edges[Math.min(y+f,m.height)],m.longitude_edges[Math.min(x+f,m.width)],m.latitude_edges[y]]}
}

// Follow the actual mask, including new dry cells when a finer tile replaces a preview.
function shore(ctx:CanvasRenderingContext2D,axes:Axes,scene:Scene){
  const {cols,rows}=axes,wet=new Uint8Array(cols.length*rows.length)
  for(const y of axes.yRuns)for(const x of axes.xRuns){
    const a=frameTile(scene.left,y.block,x.block)
    if(!a)continue
    for(let j=y.start;j<y.end;j++)for(let i=x.start;i<x.end;i++)
      wet[j*cols.length+i]=Number.isFinite(sample(a,cols[i],rows[j]))?1:2
  }
  ctx.fillStyle=getComputedStyle(document.documentElement).getPropertyValue('--coast')
  ctx.shadowColor='rgba(62,224,208,.55)';ctx.shadowBlur=5
  ctx.beginPath()
  for(let j=1;j<rows.length-1;j++)for(let k=j*cols.length+1;k<(j+1)*cols.length-1;k++){
    if(wet[k]===2&&(wet[k-1]===1||wet[k+1]===1||wet[k-cols.length]===1||wet[k+cols.length]===1))
      ctx.rect(k%cols.length,j,1,1)
  }
  ctx.fill()
  ctx.shadowBlur=0
}
function grid(ctx:CanvasRenderingContext2D,w:number,h:number,[west,south,east,north]:number[]){
  const dx=(east-west)/w,dy=(north-south)/h
  const step=[.01,.02,.05,.1,.2,.5,1,2,5,10,15,30,60].find(s=>s/dx>=136)||60
  const size=14*Number(getComputedStyle(document.documentElement).getPropertyValue('--scale'))
  ctx.font='600 '+size+'px Barlow, sans-serif'
  const top=document.querySelector('header')!.getBoundingClientRect().bottom
  const bottom=document.querySelector('footer')!.getBoundingClientRect().top
  const panel=document.querySelector<HTMLElement>('#point:not([hidden]),#management:not([hidden])')
  // offsetLeft excludes the entrance animation's temporary translation.
  const limit=panel?.offsetLeft??w
  const edge=Math.min(limit-54,(180-west)/dx+9)
  ctx.beginPath()
  const labels:[string,number,number][]=[]
  const label=(v:number,axis:string)=>Math.abs(+v.toFixed(2))+'°'+(Math.abs(v)<.0001?'':axis)
  for(let v=Math.ceil(Math.max(-180,west)/step)*step;v<=Math.min(180,east)+.00001;v+=step){
    const x=(v-west)/dx
    ctx.moveTo(x,0);ctx.lineTo(x,h)
    if(x>45&&x<edge-48&&Math.abs(v)<180)labels.push([label(v,v<0?'W':'E'),x+5,Math.max(top+26,(north-90)/dy+22)])
  }
  for(let v=Math.ceil(Math.max(-90,south)/step)*step;v<=Math.min(90,north)+.00001;v+=step){
    const y=(north-v)/dy
    ctx.moveTo(0,y);ctx.lineTo(w,y)
    if(edge>0&&y>top+44&&y<bottom-8&&Math.abs(v)<90)labels.push([label(v,v<0?'S':'N'),edge,y-6])
  }
  ctx.strokeStyle='rgba(196,235,255,.17)';ctx.lineWidth=1;ctx.stroke()
  ctx.strokeStyle='rgba(3,11,20,.78)';ctx.lineJoin='round';ctx.lineWidth=3
  ctx.fillStyle='#e6f4fa'
  for(const [label,x,y] of labels){ctx.strokeText(label,x,y);ctx.fillText(label,x,y)}
}

export function renderer(surface:HTMLCanvasElement,canvas:HTMLCanvasElement,overlay:HTMLCanvasElement,invalidate:()=>void){
  const ctx=canvas.getContext('2d')!,top=overlay.getContext('2d')!
  let gpu:ReturnType<typeof makeRenderer>=null,axes:Axes|undefined,last=''
  function enable(){
    try{gpu=makeRenderer(surface)}catch(e){console.warn('WebGL2 初始化失败，使用 Canvas 2D',e)}
  }
  enable()
  surface.addEventListener('webglcontextlost',e=>{e.preventDefault();gpu=null;invalidate()})
  surface.addEventListener('webglcontextrestored',()=>{enable();invalidate()})
  return (scene:Scene|undefined,scale:Scale,lines:boolean,[w,h]:number[],extent:number[])=>{
    if(!w||!h)return
    for(const c of [canvas,overlay])if(c.width!==w||c.height!==h){c.width=w;c.height=h}
    if(!scene){
      surface.hidden=true;ctx.clearRect(0,0,w,h);top.clearRect(0,0,w,h);last='';return
    }
    const meta=scene.left.metadata
    const key=[w,h,...extent,meta.version].join('/')
    if(axes?.key!==key)axes=pixelAxes(w,h,extent,meta)
    const accelerated=gpu?.(w,h,axes,scene,scale)??false
    surface.hidden=!accelerated;canvas.hidden=accelerated
    if(!accelerated)paintCPU(ctx,w,h,axes,scene,scale)
    const overlayKey=[axes.key,lines,scene.left.factor,scene.left.depthIndex,scene.left.tiles.size,document.documentElement.className,document.getElementById('point')!.hidden,document.getElementById('management')!.hidden].join('/')
    if(last!==overlayKey){
      top.clearRect(0,0,w,h)
      shore(top,axes,scene)
      if(lines)grid(top,w,h,extent)
      last=overlayKey
    }
  }
}
