export const names: Record<string, string> = {
  set_map_view: '调整地图显示',
  region_info: '查找海域',
  list_datasets: '查询数据集',
  dataset_metadata: '读取数据集信息',
  list_forecast_series: '查询预报来源',
  point_timeseries: '读取格点时间序列',
}
export const fields: Record<string, string> = {
  view: '视图',
  contours: '等值线',
  names: '地名',
  lines: '经纬网',
  playing: '播放',
  loop: '循环播放',
  speed: '播放倍率',
  card: '卡片',
  region_id: '海域',
  show_on_map: '切换视角',
  start_offset: '起始偏移 (天)',
  end_offset: '结束偏移 (天)',
  dataset_id: '数据集',
  time: '时次',
  base_date: '基准日',
  forecast_id: '预报序列',
  longitude: '经度',
  latitude: '纬度',
  depth_m: '深度 (m)',
  provider: '来源',
  method: '方法',
}

// Animate independently from network reads so a slow renderer never stalls SSE.
export function typewriter(el: HTMLElement, scroll: () => void, signal: AbortSignal) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  const text = document.createTextNode('')
  let target = '',
    cursor = 0,
    frame = 0,
    last = 0
  let finish: (() => void) | undefined
  function stop() {
    cancelAnimationFrame(frame)
    frame = 0
    el.classList.remove('asst-typing')
    finish?.()
    finish = undefined
  }
  signal.addEventListener('abort', stop, { once: true })
  function tick(now: number) {
    frame = 0
    if (signal.aborted) return
    const fast = reduced.matches || document.hidden || !el.getClientRects().length
    const dt = Math.min(80, now - last)
    if (fast || dt >= 16) {
      last = now
      const count = fast
        ? target.length
        : Math.max(1, Math.floor(dt / 23), Math.ceil(((target.length - cursor) * dt) / 210))
      let end = Math.min(target.length, cursor + count)
      if (end < target.length && /[\uDC00-\uDFFF]/.test(target[end])) end++
      text.appendData(target.slice(cursor, end))
      cursor = end
      scroll()
    }
    if (cursor < target.length) frame = requestAnimationFrame(tick)
    else if (finish) stop()
  }
  function update(next: string) {
    if (signal.aborted) return
    if (!text.parentNode) {
      el.replaceChildren(text)
      el.classList.add('asst-typing')
    }
    if (!next.startsWith(target)) {
      cursor = 0
      text.data = ''
    }
    target = next
    if (!frame) frame = requestAnimationFrame(tick)
  }
  async function complete(final: string) {
    if (signal.aborted) return
    if (final !== target) update(final)
    if (document.hidden || reduced.matches || cursor === target.length) {
      stop()
      return
    }
    await new Promise<void>((resolve) => {
      finish = resolve
      document.addEventListener('visibilitychange', stop, { once: true, signal })
    })
    document.removeEventListener('visibilitychange', stop)
  }
  return { update, complete, stop }
}
