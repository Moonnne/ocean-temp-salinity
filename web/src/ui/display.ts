import { element as el, button } from './dom'

let toastTimer = 0
export function toast(message: string) {
  clearTimeout(toastTimer)
  const notice = el('notice')
  notice.textContent = message
  notice.hidden = false
  toastTimer = window.setTimeout(() => (notice.hidden = true), 5200)
}
export function status(message: string, ready?: number, total?: number) {
  const box = el('busy'),
    progress = el<HTMLProgressElement>('progress')
  if (!message) {
    if (document.body.classList.contains('boot')) {
      // Allow the final canvas draw to run before revealing the workbench.
      requestAnimationFrame(() =>
        requestAnimationFrame(() => {
          if (el('busyText').textContent) return
          document.body.classList.remove('boot')
          box.hidden = true
        }),
      )
      el('busyText').textContent = ''
    } else box.hidden = true
    return
  }
  el('busyText').textContent = message
  if (total && ready !== undefined) {
    progress.max = total
    progress.value = ready
  } else progress.removeAttribute('value')
  box.hidden = false
}
export function presentation(
  signal: AbortSignal,
  onChange: (active: boolean) => void,
  closeOverlays: () => void,
) {
  let active = false
  const btn = button('present')
  function change(next: boolean) {
    if (next === active) return
    active = next
    document.documentElement.classList.toggle('presentation', active)
    btn.ariaPressed = String(active)
    btn.ariaLabel = active ? '退出全屏' : '全屏'
    btn.title = active ? '退出全屏 (F / Esc)' : '全屏 (F)'
    el('presentLabel').textContent = active ? '退出全屏' : '全屏 (F)'
    onChange(active)
  }
  function exit() {
    change(false)
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => toast('请按 Esc 退出全屏'))
  }
  function toggle() {
    if (active) {
      exit()
      return
    }
    if (btn.disabled) return
    change(true)
    if (!document.fullscreenEnabled) {
      toast('浏览器未开放全屏，已切换到窗口视图')
      return
    }
    if (!document.fullscreenElement)
      void document.documentElement.requestFullscreen().catch(() => {
        if (active) toast('浏览器未开放全屏，已切换到窗口视图')
      })
  }
  btn.addEventListener('click', toggle, { signal })
  document.addEventListener(
    'fullscreenchange',
    () => {
      if (!document.fullscreenElement && active) change(false)
    },
    { signal },
  )
  window.addEventListener(
    'keydown',
    (event) => {
      if (
        event.repeat ||
        event.defaultPrevented ||
        (event.target instanceof HTMLElement &&
          event.target.closest('#assistant,[role=dialog],[role=alertdialog]'))
      )
        return
      if (event.key === 'Escape') {
        closeOverlays()
        if (active) exit()
      }
      if (event.ctrlKey || event.altKey || event.metaKey || event.key.toLowerCase() !== 'f') return
      if (
        event.target instanceof HTMLElement &&
        event.target.matches('input:not([type=range]),[contenteditable=true]')
      )
        return
      event.preventDefault()
      toggle()
    },
    { signal },
  )
}
