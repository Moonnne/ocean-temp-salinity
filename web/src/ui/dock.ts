import { element as el, button, input, select } from './dom'
import { providers, runLabel } from './format'
import type { Forecast, Provider, Mode } from '../data/types'
import type { Sequence, Timeline } from '../data/timeline'
import { icon } from './icons'

export function playState(playing: boolean) {
  button('play').innerHTML = icon(playing ? 'pause' : 'play')
  button('play').title = button('play').ariaLabel = playing ? '暂停' : '播放'
}
export function providerButtons(
  forecasts: Forecast[],
  selected: Provider | undefined,
  mode: Mode,
  change: (provider: Provider) => void,
) {
  el('sources').hidden = el('forecast').hidden = mode === 'source'
  if (!selected) {
    el('provider').replaceChildren()
    select('method').replaceChildren()
    return
  }
  document.body.style.setProperty('--tone', 'var(--' + selected + ')')
  const buttons = (Object.keys(providers) as Provider[])
    .filter((p) => forecasts.some((b) => b.provider === p))
    .map((p) => {
      const btn = document.createElement('button')
      btn.style.setProperty('--provider', 'var(--' + p + ')')
      btn.ariaPressed = String(selected === p)
      if (p === 'model') {
        btn.className = 'ai'
        btn.innerHTML = '<b>AI</b> 模型'
      } else btn.textContent = providers[p]
      btn.title = p === 'copernicus' ? 'Copernicus 官方预报' : p === 'model' ? 'AI 模型预测' : '本地算法预测'
      btn.onclick = () => change(p)
      return btn
    })
  el('provider').replaceChildren(...buttons)
}
const pos = (i: number, n: number) => (100 * i) / Math.max(1, n - 1) + '%'
const track = () => el('track')
export function labels({ times, split }: Sequence, index: number) {
  const n = times.length
  const stride = Math.max(
    1,
    Math.ceil(
      ((n - 1) * parseFloat(getComputedStyle(track()).fontSize) * 3.8) / Math.max(1, track().clientWidth),
    ),
  )
  const marks: HTMLElement[] = []
  for (let i = 0; i < n; i += stride) {
    if (n - 1 - i < stride && i !== n - 1 && i !== 0) break
    marks.push(mark(i))
  }
  if (n > 1 && (n - 1) % stride) marks.push(mark(n - 1))
  function mark(i: number) {
    const tick = document.createElement('span')
    tick.dataset.index = String(i)
    tick.textContent = times[i].slice(5, 10).replace('-', '/')
    tick.style.left = pos(i, n)
    tick.classList.toggle('selected', i === index)
    return tick
  }
  el('marks').replaceChildren(...marks)
  el('ruler').style.backgroundSize = ((100 / Math.max(1, n - 1)) * stride) / 4 + '% 100%'
  const base = input('date').value
  const marker = times.findIndex((t) => t.slice(0, 10) === base)
  el('baseMark').hidden = marker < 0
  el('baseMark').style.left = pos(marker, n)
  track().style.setProperty('--split', split === n ? '100%' : pos(Math.max(0, split - 1), n))
}
export function buildDock(seq: Sequence, index: number, base: string) {
  const { times } = seq
  el('timeTip').hidden = true
  input('date').value = base
  el('dateText').textContent = base
  if (index < 0) {
    el('clock').textContent = '—'
    el('kind').textContent = '缺测'
    button('prev').disabled = button('next').disabled = true
  }
  const range = input('timeline')
  range.max = String(Math.max(0, times.length - 1))
  range.disabled = button('play').disabled = times.length < 2
  range.value = String(Math.max(index, 0))
  labels(seq, index)
}
export function setTime(seq: Sequence, i: number, weight: number) {
  const { times, split, forecast: series } = seq
  const t = Date.parse(times[i]),
    time = new Date(weight ? t + (Date.parse(times[i + 1]) - t) * weight : t).toISOString()
  const forecast = i >= split
  const name = weight ? '插值' : forecast ? '预报' : '源场'
  const range = input('timeline')
  // Interpolation advances only the visual cursor. Keep the date control on a real sample.
  const label = time.slice(5, 16).replace('T', ' ') + ' UTC'
  if (el('clock').textContent !== label) el('clock').textContent = label
  track().style.setProperty('--pos', pos(i + weight, times.length))
  if (weight && el('kind').textContent === name && range.valueAsNumber === i) return
  range.value = String(i)
  button('prev').disabled = i <= 0
  button('next').disabled = i >= times.length - 1
  range.setAttribute(
    'aria-valuetext',
    times[i].slice(0, 16).replace('T', ' ') + ' UTC · ' + (forecast ? '预报' : '源场'),
  )
  el('kind').textContent = name
  el('kind').classList.toggle('forecast', forecast)
  el('kind').title = forecast && series ? runLabel(series) : ''
  const active = el('marks').querySelector<HTMLElement>('.selected')
  if (active?.dataset.index !== String(i)) {
    active?.classList.remove('selected')
    el('marks')
      .querySelector('[data-index="' + i + '"]')
      ?.classList.add('selected')
  }
}

function previewTime(times: () => string[]) {
  const slider = input('timeline'),
    tip = el('timeTip')
  slider.onpointermove = (e) => {
    const rect = el('track').getBoundingClientRect(),
      list = times(),
      n = list.length - 1
    if (n <= 0) return
    const i = Math.max(0, Math.min(n, Math.round(((e.clientX - rect.left) * n) / rect.width)))
    tip.textContent = list[i].slice(0, 16).replace('T', ' ') + ' UTC'
    tip.hidden = false
    const inset = tip.offsetWidth / 2 + 6
    tip.style.left = Math.max(inset, Math.min(innerWidth - inset, rect.left + (i / n) * rect.width)) + 'px'
    const ceiling = button('dockToggle').getBoundingClientRect().top
    tip.style.top = Math.min(rect.top - 46, ceiling - 6) - tip.offsetHeight + 'px'
  }
  const dismiss = () => (tip.hidden = true)
  slider.onpointerleave = slider.onpointercancel = slider.onblur = dismiss
  slider.addEventListener('pointerup', (e) => {
    if (e.pointerType !== 'mouse') dismiss()
  })
  window.addEventListener('resize', dismiss)
}

export function bindTransport(timeline: Timeline, enabled: () => boolean, cancelPending: () => void) {
  let seekTimer = 0
  const seek = (i: number, autoplay = false) => {
    if (!enabled() || i < 0 || i >= timeline.seq.times.length) return
    clearTimeout(seekTimer)
    cancelPending()
    timeline.seek(i, autoplay)
  }
  button('prev').onclick = () => seek(Math.max(0, timeline.index - 1))
  button('next').onclick = () => seek(Math.min(timeline.seq.times.length - 1, timeline.index + 1))
  const speed = select('speed'),
    loop = button('loop')
  speed.value = String(timeline.speed)
  speed.onchange = () => {
    timeline.speed = Number(speed.value)
  }
  loop.onclick = () => {
    timeline.loop = !timeline.loop
    loop.ariaPressed = String(timeline.loop)
    loop.title = timeline.loop ? '关闭循环' : '开启循环'
    if (!timeline.loop && timeline.playing && timeline.index === timeline.seq.times.length - 1)
      seek(timeline.index)
  }
  previewTime(() => timeline.seq.times)
  button('play').onclick = () => {
    const i = timeline.index
    if (timeline.playing) seek(i)
    else seek(i < 0 || i >= timeline.seq.times.length - 1 ? 0 : i, true)
  }
  const slider = input('timeline')
  let scrubbed = -1
  slider.oninput = () => {
    if (!enabled()) return
    timeline.stop()
    clearTimeout(seekTimer)
    cancelPending()
    const i = slider.valueAsNumber
    scrubbed = -1
    setTime(timeline.seq, i, 0)
    seekTimer = window.setTimeout(() => {
      scrubbed = i
      seek(i)
    }, 85)
  }
  slider.onchange = () => {
    clearTimeout(seekTimer)
    if (slider.valueAsNumber !== scrubbed) seek(slider.valueAsNumber)
    scrubbed = -1
  }
  return {
    cancelScrub: () => {
      clearTimeout(seekTimer)
      scrubbed = -1
    },
  }
}
