// OL uses continuous longitude. Only data access and displayed coordinates wrap.
export const longitude=(x:number)=>x-360*Math.floor((x+180)/360)
export const geographic=([x,y]:number[])=>[longitude(x),y]
export const near=(x:number,center:number)=>x+360*Math.round((center-x)/360)
export function bounds([west,south,east,north]:number[]){
  const all=east-west>=360-1e-9
  return [all?-180:longitude(west),Math.max(-90,south),all?180:longitude(east),Math.min(90,north)]
}
