import type { ToolStep } from '../data/assistant'

const names: Record<string, string> = {
  list_datasets: '查询数据集',
  dataset_metadata: '读取数据集信息',
  list_forecast_series: '查询预报来源',
  point_timeseries: '读取格点时间序列',
}
const fields: Record<string, string> = {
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

function label(tag: string, text: string) {
  const el = document.createElement(tag)
  el.textContent = text
  return el
}

export function activity() {
  const root = document.createElement('details')
  root.className = 'asst-activity'
  const title = document.createElement('summary')
  root.append(title)
  const steps = new Map<string, HTMLDetailsElement>()
  const failures = new Set<string>()
  function update(step: ToolStep) {
    const { call_id: id, ok } = step
    let row = steps.get(id)
    if (!row) {
      row = document.createElement('details')
      row.append(document.createElement('summary'))
      steps.set(id, row)
      root.append(row)
    }
    const name = names[step.name] ?? '工具调用'
    row.dataset.state = ok === undefined ? 'running' : ok ? 'success' : 'failed'
    const summary = row.querySelector('summary')!
    summary.replaceChildren(
      label('span', name),
      label('small', ok === undefined ? '执行中' : ok ? '完成' : '失败'),
    )
    if (step.duration_ms !== undefined) {
      const ms = step.duration_ms
      summary.append(
        label('time', ms >= 1000 ? (ms / 1000).toFixed(2) + ' s' : ms < 1 ? '<1 ms' : Math.round(ms) + ' ms'),
      )
    }
    const detail = document.createElement('dl')
    for (const [key, value] of Object.entries(step.arguments)) {
      detail.append(label('dt', fields[key] ?? key), label('dd', String(value)))
    }
    if (step.summary) detail.append(label('dt', '结果'), label('dd', step.summary))
    row.replaceChildren(summary, detail)
    if (ok === false) failures.add(id)
    root.classList.toggle('running', ok === undefined)
    title.textContent =
      ok === undefined
        ? '正在' + name
        : '已执行 ' + steps.size + ' 项操作' + (failures.size ? ' · ' + failures.size + ' 项失败' : '')
  }
  return { root, update }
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
