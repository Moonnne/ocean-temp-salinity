export interface Dataset {dataset_id:string; variable:string}
export type Provider = 'copernicus'|'algorithm'|'model'
export type Mode = 'source'|'forecast'|'combined'
export interface Run {
  provider:Provider; method:string; forecast_id:string; batch_date:string; run_time:string|null
}
export interface Batch extends Run, Dataset {times:string[]; versions:Record<string,string>}
export interface Meta extends Dataset, Partial<Run> {
  version:string; times:string[]; selected_time:string; depths_m:number[]; units:string
  width:number; height:number; longitude_edges:number[]; latitude_edges:number[]
  grid_id:string; block_size:number; available_factors:number[]; data_type:'source'|'forecast'
  available_at?:string; layer_available_at?:(string|null)[]
}
export interface Block {
  block_row:number; block_col:number; source_row_start:number; source_col_start:number
  source_width:number; source_height:number; width:number; height:number; bbox:number[]; url:string
}
export interface Manifest {
  factor:number; scale_factor:number; blocks:Block[]; aggregation:string; depth_m:number
}
export interface Tile extends Block {factor:number; values:Float32Array}
export interface Frame {metadata:Meta; depthIndex:number; factor:number; preview:boolean; tiles:Map<string,Tile>;blockCount?:number;bytes?:number;ready?:number}
export interface Scene {left:Frame; right?:Frame; weight:number}
type Value = number|null
export interface Series extends Dataset {
  units:string|null; depth_m:number; cell:{center:number[];bbox:number[];factor:number}
  history:{dates:string[];values:Value[]}; baseline:{date:string;value:Value}
  forecast:{dates:string[];series:(Run & {values:Value[]})[]}
  comparison?:Run & Dataset & {
    rows:{time:string;version:string;available_at:string|null;on_time:boolean;prediction:Value;reference:Value;error:Value;units:string}[]
    count:number; units:string|null; mae:Value; rmse:Value
  }
}
export const providers = {copernicus:'官方', algorithm:'算法', model:'模型'}
export const styles:Record<string,{label:string;palette:string;range:number[]}> = {
  thetao:{label:'海水位温',palette:'thermal',range:[-2,35]},
  so:{label:'实用盐度',palette:'haline',range:[30,38]}
}
export const demo = new URLSearchParams(location.search).get('demo')==='1'
export const utcDay = (date=new Date())=>date.toISOString().slice(0,10)
export const matchDepth = (levels:number[],depth:number)=>levels.findIndex(z=>Math.abs(z-depth)<=.0001)
export const unitLabel = (u:string)=>u==='degrees_C'?'°C':u==='1e-3'?'PSU':u
const methods=new Map([
  ['operational','业务预报'],['damped_trend','阻尼趋势'],
  ['recent_change','近期变化'],['persistence','持续性基线']
])
export function methodLabel(provider:Provider,method:string){
  return provider==='model'?'AI 模型 · '+method:methods.get(method)??method
}
export function runLabel(run:Run){
  const name=methodLabel(run.provider,run.method)
  return run.provider==='copernicus'?'Copernicus · '+name:name
}
export function element<T extends HTMLElement=HTMLElement>(id:string){return document.getElementById(id) as T}
export const input = (id:string)=>element<HTMLInputElement>(id)
export const select = (id:string)=>element<HTMLSelectElement>(id)
export const button = (id:string)=>element<HTMLButtonElement>(id)
