import {demo} from './types'

export interface Preferences {
  smooth?:boolean;contours?:boolean;names?:boolean
  center?:number[];zoom?:number;world?:boolean;dataset?:string;time?:string;mode?:string;forecastId?:string;point?:number[];depth?:number
  colorDataset?:string;cmoceanPalette?:string;minimum?:number;maximum?:number;steps?:string;opacity?:string;lines?:boolean
}
// Keep previews separate from the user's real view and dataset.
const key=demo?'ots_salinity_map_demo':'ots_salinity_map'
export function readPrefs():Preferences {
  try{
    const part=document.cookie.split('; ').find(x=>x.startsWith(key+'='))
    return part?JSON.parse(decodeURIComponent(part.slice(key.length+1)))??{}:{}
  }catch{return {}}
}
export function savePrefs(prefs?:Preferences){
  try{
    document.cookie=key+'='+(prefs?encodeURIComponent(JSON.stringify(prefs)):'')+
      '; Path=/; Max-Age='+(prefs?31536000:0)+'; SameSite=Lax'
  }catch{/* Browsers may disable cookies for local files. */}
}
