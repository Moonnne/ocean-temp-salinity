import {element as el,button} from './types'

let toastTimer=0
export function toast(message:string){
  const intro=el<HTMLDialogElement>('cover')
  if(intro.open){
    intro.onclose=()=>{intro.onclose=null;toast(message)}
    return
  }
  clearTimeout(toastTimer)
  const notice=el('notice')
  notice.textContent=message;notice.hidden=false
  toastTimer=window.setTimeout(()=>notice.hidden=true,5200)
}
export function status(message:string,ready?:number,total?:number){
  const box=el('busy'),progress=el<HTMLProgressElement>('progress')
  if(!message){
    document.body.classList.remove('boot')
    box.hidden=true
    return
  }
  el('busyText').textContent=message
  if(total&&ready!==undefined){progress.max=total;progress.value=ready}
  else progress.removeAttribute('value')
  box.hidden=false
}
export function cover(){
  const dialog=el<HTMLDialogElement>('cover')
  let seen=false
  try{seen=sessionStorage.getItem('oceanIntro')==='1'}catch{/* local file storage may be unavailable */}
  if(seen&&new URLSearchParams(location.search).get('cover')!=='1')return
  dialog.showModal()
  const dismiss=()=>{
    if(dialog.classList.contains('leaving'))return
    dialog.classList.add('leaving')
    try{sessionStorage.setItem('oceanIntro','1')}catch{/* private browsing */}
    setTimeout(()=>{dialog.close();window.removeEventListener('keydown',key,true)},320)
  }
  function key(e:KeyboardEvent){
    e.preventDefault();e.stopImmediatePropagation();dismiss()
  }
  window.addEventListener('keydown',key,true)
  dialog.oncancel=e=>{e.preventDefault();dismiss()}
  button('enter').onclick=dismiss
}
export function presentation(onChange:(active:boolean)=>void,closeOverlays:()=>void){
  let active=false
  const btn=button('present')
  function change(next:boolean){
    if(next===active)return
    active=next
    document.documentElement.classList.toggle('presentation',active)
    btn.ariaPressed=String(active)
    btn.title=active?'退出演示 (F / Esc)':'演示模式 (F)'
    el('presentLabel').textContent=active?'退出演示':'演示模式'
    onChange(active)
  }
  function exit(){
    change(false)
    if(document.fullscreenElement)void document.exitFullscreen().catch(()=>toast('请按 Esc 退出全屏'))
  }
  function toggle(){
    if(active){exit();return}
    if(btn.disabled)return
    change(true)
    if(!document.fullscreenEnabled){toast('浏览器未开放全屏，已在窗口内演示');return}
    if(!document.fullscreenElement)void document.documentElement.requestFullscreen().catch(()=>{
      if(active)toast('浏览器未开放全屏，已在窗口内演示')
    })
  }
  btn.onclick=toggle
  document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement&&active)change(false)})
  window.addEventListener('keydown',event=>{
    if(event.repeat||event.defaultPrevented)return
    if(event.key==='Escape'){
      closeOverlays()
      if(active)exit()
    }
    if(event.ctrlKey||event.altKey||event.metaKey||event.key.toLowerCase()!=='f')return
    if(event.target instanceof HTMLElement&&event.target.matches('input:not([type=range]),[contenteditable=true]'))return
    event.preventDefault();toggle()
  })
}
