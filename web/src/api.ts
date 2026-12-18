import {demo} from './types'
import type {Batch,Dataset,Manifest,Meta,Series} from './types'
import {simulate} from './demo/fields'

const base='/api/v1'
async function send(path:string, init:RequestInit={}) {
  const url=path.startsWith('/api/')?path:base+path
  const response=await (demo?simulate(url,init.signal):fetch(url,init))
  if(response.status===304)return response
  if(!response.ok){
    if([404,409].includes(response.status)&&url.includes('forecast_id='))throw Error('预报已更新或过期，请刷新目录')
    if(response.status===409)throw Error('数据版本已更新，请刷新目录')
    const body=await response.json().catch(()=>({}))
    throw Error(body.message || 'HTTP '+response.status)
  }
  return response
}
async function unwrap<T>(response:Response):Promise<T>{
  const body=await response.json()
  if(body.code!==0)throw Error(body.message)
  return body.data
}
const get=async<T>(path:string,signal?:AbortSignal)=>unwrap<T>(await send(path,{signal}))
export const types=()=>get<Dataset[]>('/datasets/types')
export const sources=()=>get<Dataset[]>('/datasets')
export async function catalog(tag?:string|null){
  const res=await send('/forecasts',{headers:tag?{'If-None-Match':tag}:{}})
  return {tag:res.headers.get('ETag'),batches:res.status===304?null:await unwrap<Batch[]>(res)}
}
export function metadata(dataset:string,params=new URLSearchParams(),signal?:AbortSignal){
  return get<Meta>('/datasets/'+encodeURIComponent(dataset)+'/metadata?'+params,signal)
}
export const manifest=(params:URLSearchParams,signal:AbortSignal)=>get<Manifest>('/field?'+params,signal)
export async function binary(url:string,signal:AbortSignal){
  const response=await send(url,{signal})
  if(!response.headers.get('content-type')?.includes('application/octet-stream'))throw Error('数值块媒体类型错误')
  return response.arrayBuffer()
}
export const point=(params:URLSearchParams,signal:AbortSignal)=>get<Series>('/field/timeseries?'+params,signal)

type Receipt={upload_id:string;original_filename:string;filename:string;status:'queued';dataset_id:string}
type Task={status:'queued'|'processing'|'failed'|'published';reason:string|null}
export type UploadStage='uploading'|'queued'|'processing'|'published'|'pending'
export async function upload(dataset:string,file:File,report:(stage:UploadStage,message:string)=>void){
  if(demo)throw Error('演示数据不支持上传')
  const data=new FormData()
  data.set('dataset_id',dataset);data.set('file',file);data.set('filename',file.name)
  report('uploading','正在上传文件…')
  const receipt=await unwrap<Receipt>(await send('/datasets/uploads',{method:'POST',body:data}))
  report('queued',receipt.original_filename+' 已加入预处理队列')
  for(let i=0;i<60;i++){
    await new Promise(resolve=>setTimeout(resolve,2000))
    const task=await get<Task>('/datasets/uploads/'+receipt.upload_id)
    if(task.status==='failed')throw Error(task.reason||'预处理失败')
    if(task.status==='published'){report('published',receipt.original_filename+' 已发布，请刷新目录。');return}
    report(task.status,task.status==='processing'?'正在预处理文件，请稍候…':'正在排队，等待预处理…')
  }
  report('pending','任务仍在执行，查询编号 '+receipt.upload_id)
}
