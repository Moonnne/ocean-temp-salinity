import {longitude} from './world'
import {land} from './atlas'
import type {Frame} from '../types'
import type {Scale} from '../palette'

export interface MapSettings {
  moving:boolean;lines:boolean;names:boolean;contours:boolean;smooth:boolean;left:number;right:number;bottom:number
}
// Longitude, latitude, maximum degrees/pixel, Chinese label, English subtitle.
// Country names use the land style. The small scale labels give way to local names.
const places:[number,number,number,string,string?][]=[
  [-131,-10,1,'太平洋','PACIFIC OCEAN'],[-38,31,1,'北大西洋','NORTH ATLANTIC'],
  [-14,-26,1,'南大西洋','SOUTH ATLANTIC'],[74,-23,1,'印度洋','INDIAN OCEAN'],
  [39,79,1,'北冰洋','ARCTIC OCEAN'],[34,-57,1,'南大洋','SOUTHERN OCEAN'],
  [145,12,1,'西太平洋','WEST PACIFIC'],[103,36,1,'中国'],[115.4,33,.055,'中国'],[92,60,1,'俄罗斯'],[-102,39,1,'美国'],
  [-108,59,1,'加拿大'],[-53,-11,1,'巴西'],[134,-25,1,'澳大利亚'],[78,22,1,'印度'],
  [2,20,1,'撒哈拉沙漠'],[22,-7,1,'非洲'],[-43,73,1,'格陵兰岛'],[62,-80,1,'南极洲'],
  [114.8,13.7,.115,'南海','South China Sea'],[124.8,28.5,.10,'东海','East China Sea'],
  [123.5,35.1,.071,'黄海','Yellow Sea'],[119.5,38.6,.042,'渤海','Bohai Sea'],
  [134.5,39.8,.10,'日本海','Sea of Japan'],[135.4,17.4,.13,'菲律宾海','Philippine Sea'],
  [138,30.4,.115,'黑潮区','Kuroshio'],[88,13,.12,'孟加拉湾','Bay of Bengal'],
  [62,14,.13,'阿拉伯海','Arabian Sea'],[38,21,.08,'红海','Red Sea'],
  [17,35,.13,'地中海','Mediterranean Sea'],[3,56,.09,'北海','North Sea'],
  [-90,25,.11,'墨西哥湾','Gulf of Mexico'],[-75,15,.11,'加勒比海','Caribbean Sea'],
  [-2,1.2,.15,'几内亚湾','Gulf of Guinea'],[-62,38,.14,'湾流区','Gulf Stream'],
  [-125,6,.12,'赤道逆流区','Equatorial Countercurrent'],[-100,-3,.11,'赤道冷舌','Equatorial Cold Tongue'],
  [142,46,.09,'鄂霍次克海','Sea of Okhotsk'],[122.7,22,.05,'台湾东部海域','East of Taiwan'],
  [138.4,36.3,.105,'日本'],[127.8,36.5,.05,'韩国'],[121.5,16.5,.06,'菲律宾'],[106,17,.045,'越南'],
  [11,7,.085,'尼日利亚'],[-6.7,7.5,.055,'科特迪瓦'],
  [1,-8,.07,'安哥拉海盆','Angola Basin'],[150.4,34.3,.07,'黑潮延伸体','Kuroshio Extension']
]
const occupied:number[][]=[]
function reserve(x:number,y:number,rx:number,ry:number){
  if(occupied.some(([a,b,w,h])=>Math.abs(a-x)<w+rx&&Math.abs(b-y)<h+ry))return false
  occupied.push([x,y,rx,ry]);return true
}

export function geography(ctx:CanvasRenderingContext2D,west:number,north:number,r:number,settings:MapSettings){
  const {width:w,height:h}=ctx.canvas,edge=w-settings.right-10
  const top=document.querySelector('header')!.offsetHeight,bottom=settings.bottom
  occupied.length=0
  ctx.save();ctx.lineJoin='round'
  const size=Number(getComputedStyle(document.documentElement).getPropertyValue('--scale'))
  if(settings.lines){
    const step=[.01,.02,.05,.1,.2,.5,1,2,5,10,15,30,60].find(s=>s/r>=132)||60
    const label=(v:number,axis:string)=>Math.abs(+v.toFixed(2))+'°'+(Math.abs(v)<.0001?'':axis)
    const labels:[string,number,number][]=[]
    ctx.beginPath()
    for(let v=Math.ceil(west/step)*step;v<=west+w*r+1e-6;v+=step){
      const x=(v-west)/r
      ctx.moveTo(x,0);ctx.lineTo(x,h)
      const lon=longitude(v)
      if(x>32&&x<edge-36)labels.push([label(lon,lon<0?'W':'E'),x,top+15])
    }
    for(let v=Math.ceil(Math.max(-90,north-h*r)/step)*step;v<=Math.min(90,north)+1e-6;v+=step){
      const y=(north-v)/r
      ctx.moveTo(0,y);ctx.lineTo(w,y)
      if(y>top+35&&y<bottom-10&&Math.abs(v)<90)labels.push([label(v,v<0?'S':'N'),edge-22,y-9])
    }
    ctx.lineWidth=1;ctx.strokeStyle='#e2ebff23';ctx.stroke()
    ctx.font='600 '+13*size+'px Barlow,sans-serif';ctx.textAlign='center';ctx.textBaseline='middle'
    ctx.lineWidth=3;ctx.strokeStyle='#080c1499';ctx.fillStyle='#e2e8f0'
    for(const [label,x,y] of labels){
      occupied.push([x,y,25,10])
      ctx.strokeText(label,x,y);ctx.fillText(label,x,y)
    }
  }
  if(settings.names)for(const [lng,lat,max,name,en] of places)
  for(let lon=lng+360*Math.ceil((west-lng)/360);lon<=west+w*r;lon+=360){
    const x=(lon-west)/r,y=(north-lat)/r,major=max===1
    if((name==='中国'&&major&&r<.055)||r>max||(major&&en&&r<.095)||x<55||x>edge-50||y<top+46||y>bottom-48)continue
    if(x<settings.left+45&&y<536)continue
    const font=(en?(major?18:16):15)*size
    ctx.textAlign='center';ctx.textBaseline='middle'
    ctx.font='500 '+font+'px Microsoft YaHei,sans-serif'
    ctx.letterSpacing=en?major?'6px':'2px':'4px'
    if(!reserve(x,y,Math.max(ctx.measureText(name).width/2+6,(en?.length??0)*3.4),en?24:14))continue
    ctx.shadowColor='#040b19ac';ctx.shadowBlur=5
    ctx.lineWidth=3;ctx.strokeStyle='#0c14247a';ctx.fillStyle=en?'#f1f5f9f2':'#a8b7d0a8'
    if(en)ctx.strokeText(name,x,y-6)
    ctx.fillText(name,x,y-(en?6:0))
    if(en){
      ctx.font='500 '+12*size+'px Barlow,sans-serif';ctx.letterSpacing=major?'1.6px':'.7px'
      ctx.lineWidth=2.6;ctx.strokeText(en,x,y+13);ctx.fillStyle='#e7f3ffff';ctx.fillText(en,x,y+13)
    }
  }
  ctx.restore()
}

// Sample on cell centres, decimating only at overview scales. Cases 5 and 10
// use the centre value to resolve the saddle. A missing corner breaks the line.
export function isolines(ctx:CanvasRenderingContext2D,west:number,north:number,r:number,frame:Frame,scale:Scale,
    settings:MapSettings,read:(col:number,row:number)=>number){
  const {metadata:m,factor:f}=frame,{width:w,height:h}=ctx.canvas
  const salt=m.variable==='so',ratio=(scale.maximum-scale.minimum)/(salt?8:37)
  const spacing=salt?(r>.067 ? .5 : r>.013 ? .25 : .125):(r>.14 ? 4 : r>.067 ? 2 : r>.013 ? 1 : .5)
  const interval=spacing*Math.max(.125,Math.min(8,2**Math.round(Math.log2(ratio))))
  const stride=f*Math.max(1,Math.floor(r*m.width/360*5/f))
  function axis(edges:number[],start:number,direction:number,limit:number){
    const result:number[][]=[]
    const first=direction===1?Math.floor((start-edges[0])/360)-1:0
    const last=direction===1?Math.floor((start+limit*r-edges[0])/360)+1:0
    for(let world=first;world<=last;world++)for(let i=0;i<edges.length-1;i+=stride){
      const p=((edges[i]+edges[Math.min(i+f,edges.length-1)])/2+360*world-start)*direction/r
      if(p< -Math.max(8,stride*360/m.width/r))continue
      result.push([p,i])
      if(p>limit)return result
    }
    return result
  }
  const xs=axis(m.longitude_edges,west,1,w),ys=axis(m.latitude_edges,north,-1,h)
  const data=ys.map(([,row])=>Float32Array.from(xs,([,col])=>read(col,row)))
  const major=new Path2D(),minor=new Path2D(),labels:[number,number,number][]=[]
  const count=occupied.length,mask=land()
  function clearOfCoast(x:number,y:number){
    for(let j=-11;j<=11;j+=5.5)for(let i=-23;i<=23;i+=4.6){
      const row=Math.round((90-north+(y+j)*r)*12),col=Math.round((longitude(west+(x+i)*r)+180)*12)%4320
      if(mask[row*4320+col])return false
    }
    return true
  }
  const bottom=settings.bottom
  for(let j=1;j<ys.length;j++)for(let i=1;i<xs.length;i++){
    const a=data[j-1][i-1],b=data[j-1][i],c=data[j][i],d=data[j][i-1]
    if(!Number.isFinite(a+b+c+d))continue
    const min=Math.max(scale.minimum,Math.min(a,b,c,d)),max=Math.min(scale.maximum,Math.max(a,b,c,d))
    const x=xs[i-1][0],y=ys[j-1][0],dx=xs[i][0]-x,dy=ys[j][0]-y
    for(let k=Math.ceil(min/interval);k<=Math.floor(max/interval);k++){
      const t=k*interval
      const crossings:number[][]=[]
      if((a<t)!==(b<t))crossings.push([x+dx*(t-a)/(b-a),y])
      if((b<t)!==(c<t))crossings.push([x+dx,y+dy*(t-b)/(c-b)])
      if((d<t)!==(c<t))crossings.push([x+dx*(t-d)/(c-d),y+dy])
      if((a<t)!==(d<t))crossings.push([x,y+dy*(t-a)/(d-a)])
      if(crossings.length===4&&((a<t)!==((a+b+c+d)/4<t)))crossings.push(crossings.shift()!)
      const path=k%2?minor:major
      for(let n=1;n<crossings.length;n+=2){
        const [x1,y1]=crossings[n-1],[x2,y2]=crossings[n]
        path.moveTo(x1,y1);path.lineTo(x2,y2)
        const px=(x1+x2)/2,py=(y1+y2)/2
        if(k%2||Math.abs(y2-y1)>Math.abs(x2-x1)*.72||Math.abs(x2-x1)<dx*.65)continue
        if(py<112||py>bottom-70||px<Math.max(115,py<565?settings.left+60:0)||px>w-settings.right-70)continue
        if((i*7+j*11)%19===0&&clearOfCoast(px,py)&&reserve(px,py,110,49))labels.push([px,py,t])
      }
    }
  }
  occupied.length=count
  ctx.save()
  ctx.lineWidth=.8;ctx.strokeStyle='rgba(7,17,36,.23)';ctx.stroke(minor)
  ctx.lineWidth=1.05;ctx.strokeStyle='rgba(7,17,36,.36)';ctx.stroke(major)
  ctx.lineWidth=.65;ctx.strokeStyle='rgba(255,255,255,.25)';ctx.translate(0,1);ctx.stroke(major);ctx.translate(0,-1)
  ctx.font='600 12px Barlow,sans-serif';ctx.textBaseline='middle';ctx.textAlign='center'
  for(const [x,y,t] of labels){
    const label=salt?String(+t.toFixed(6)):(+t.toFixed(6))+'°C',width=ctx.measureText(label).width+14
    ctx.beginPath();ctx.roundRect(x-width/2,y-9,width,18,9)
    ctx.fillStyle='#091324b8';ctx.fill();ctx.strokeStyle='#f8fafc55';ctx.stroke()
    ctx.fillStyle='#f8fafc';ctx.fillText(label,x,y+.3)
  }
  ctx.restore()
}
