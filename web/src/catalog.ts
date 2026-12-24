import * as api from './api'
import type {Dataset,Forecast} from './types'

export interface Directory {
  sources:Dataset[]
  forecasts:Forecast[]
  tag:string|null
  entries:Dataset[]
  warning:string
}

// A temporary failure of one catalog must not discard the other or a known-good listing.
export async function discover(previous?:Directory):Promise<Directory>{
  const [a,b]=await Promise.allSettled([api.sources(),api.catalog(previous?.tag)])
  const sources=a.status==='fulfilled'?a.value:previous?.sources??[]
  const forecasts=(b.status==='fulfilled'?b.value.forecasts:null)??previous?.forecasts??[]
  const tag=b.status==='fulfilled'?b.value.tag??previous?.tag??null:previous?.tag??null
  const items=new Map<string,Dataset>()
  for(const item of [...sources,...forecasts])items.set(item.dataset_id,item)
  const entries=Array.from(items.values()).sort((a,b)=>b.variable.localeCompare(a.variable))
  const warning=a.status==='rejected'?'源场目录暂不可用':b.status==='rejected'?'预报目录暂不可用':''
  if((!entries.length&&warning)||(a.status==='rejected'&&b.status==='rejected')){
    throw Error('数据目录暂不可用')
  }
  return {sources,forecasts,tag,entries,warning}
}

export function forecastsChanged(before:Directory,after:Directory,id:string){
  if(before.forecasts===after.forecasts)return false
  const series=(d:Directory)=>d.forecasts.filter(f=>f.dataset_id===id)
  return JSON.stringify(series(before))!==JSON.stringify(series(after))
}
