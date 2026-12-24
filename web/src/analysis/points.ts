import * as api from '../data/api'
import type { Forecast, Meta, Series, Scene } from '../data/types'
import { button, element as el } from '../ui/dom'
import { unitLabel, styles, runLabel, fmt, locationLabel } from '../ui/format'
import { alignSeries, frameSample } from './series'
import { drawChart, stopChart, moveCursor } from './chart'
import { icon } from '../ui/icons'
import { profileAt } from './profileData'
import { plotProfile } from './profile'
import { downloadSeries, downloadProfile } from './csv'
import { toast } from '../ui/display'

let active: AbortController | undefined
let activeKey = ''
let lastSeries: { key: string; value: Series } | undefined
let current: Parameters<typeof loadPoint> | undefined
let tab: 'time' | 'profile' = 'time'
let csv: HTMLButtonElement
let frame: Scene | undefined
let renderCurrent: ((scene: Scene) => void) | undefined
export function followFrame(scene: Scene | undefined) {
  frame = scene
  if (scene) renderCurrent?.(scene)
}
function switchTab(next: typeof tab) {
  if (tab === next || !current) return
  tab = next
  el('point').scrollTop = 0
  void loadPoint(...current)
}
export function bindPoints() {
  csv = button('csv')
  button('timeTab').onclick = () => switchTab('time')
  button('profileTab').onclick = () => switchTab('profile')
}
let resize: ResizeObserver | undefined
export function clearPoint() {
  active?.abort()
  activeKey = ''
  lastSeries = undefined
  current = undefined
  resize?.disconnect()
  stopChart()
  renderCurrent = undefined
  el('tooltip').hidden = true
  el('point').hidden = true
  el<HTMLDetailsElement>('errors').open = false
  el<HTMLDetailsElement>('daily').open = false
  el('point').scrollTop = 0
}
export async function loadPoint(
  meta: Meta,
  depth: number,
  location: number[],
  baseDate: string,
  forecast?: Forecast,
) {
  const key = [
    tab,
    meta.dataset_id,
    baseDate,
    tab === 'profile' ? meta.version + meta.selected_time : '',
    forecast?.forecast_id,
    depth,
    ...location,
  ].join('/')
  current = [meta, depth, location, baseDate, forecast]
  if (key === activeKey) return
  activeKey = key
  active?.abort()
  resize?.disconnect()
  stopChart()
  renderCurrent = undefined
  csv.disabled = true
  csv.onclick = null
  button('timeTab').ariaPressed = String(tab === 'time')
  button('profileTab').ariaPressed = String(tab === 'profile')
  el('profile').hidden = true
  const controller = (active = new AbortController())
  const params = new URLSearchParams({
    dataset_id: meta.dataset_id,
    base_date: baseDate,
    longitude: String(location[0]),
    latitude: String(location[1]),
    depth_m: String(depth),
  })
  if (forecast) params.set('forecast_id', forecast.forecast_id)
  el('point').hidden = false
  el('tooltip').hidden = true
  el('pointIcon').innerHTML = icon(styles[meta.variable]?.icon ?? 'layers')
  el('pointTitle').textContent = styles[meta.variable]?.label ?? meta.variable
  el('pointBody').hidden = true
  el('pointInfo').textContent = '正在查询选中格点…'
  try {
    if (tab === 'profile') {
      const result = await profileAt(meta, location, controller.signal)
      if (controller.signal.aborted) return
      el('pointInfo').textContent = locationLabel(result.center) + ' · ' + result.values.length + ' 层'
      el('profile').hidden = false
      plotProfile(result, depth)
      let width = el('profilePlot').clientWidth,
        height = el('profilePlot').clientHeight
      resize = new ResizeObserver(() => {
        const plot = el('profilePlot')
        if (plot.clientWidth === width && plot.clientHeight === height) return
        width = plot.clientWidth
        height = plot.clientHeight
        plotProfile(result, depth)
      })
      resize.observe(el('profilePlot'))
      csv.disabled = false
      csv.onclick = () => downloadProfile(result)
      return
    }
    const seriesKey = params.toString()
    const data = lastSeries?.key === seriesKey ? lastSeries.value : await api.point(params, controller.signal)
    if (controller.signal.aborted) return
    const start = data.comparison?.daily[data.history.dates[0]].start ?? data.history.dates[0],
      end = data.forecast.dates.at(-1)!
    const expected = forecast?.times.filter(
      (stamp) => stamp.slice(0, 10) >= start && stamp.slice(0, 10) <= end,
    )
    if (
      forecast &&
      data.comparison &&
      (data.comparison.rows.length !== expected?.length ||
        data.comparison.rows.some((row) => row.version !== forecast.versions[row.time]))
    )
      throw Error('预报已更新，请刷新目录后重新比较')
    lastSeries = { key: seriesKey, value: data }
    showPoint(data)
    csv.disabled = false
    csv.onclick = () => downloadSeries(data)
  } catch (e) {
    if (!controller.signal.aborted) {
      activeKey = ''
      controller.abort()
      el('pointInfo').textContent = '格点数据暂不可用'
      toast((e as Error).message)
    }
  }
}
function showPoint(data: Series) {
  el('pointInfo').textContent = locationLabel(data.cell.center) + ' · ' + data.depth_m.toFixed(3) + ' m'
  el('pointBody').hidden = false
  const aligned = alignSeries(data)
  const value = el('pointValue'),
    date = el('pointDate'),
    label = el('pointSource'),
    badge = el('pointEstimate')
  el('pointUnit').textContent = unitLabel(data.units ?? '')
  let scoredDay = ''
  renderCurrent = ({ left, right, weight }) => {
    const sample = frameSample(aligned, left.metadata, right?.metadata, weight)
    const day = sample.time.slice(0, 10),
      text = fmt(sample.value)
    const stamp = day + ' ' + sample.time.slice(11, 16)
    const name =
      right && weight && left.metadata.forecast_id !== right.metadata.forecast_id
        ? '源场 → 预报'
        : left.metadata.forecast_id
          ? '预报'
          : '源场'
    if (value.textContent !== text) value.textContent = text
    if (date.textContent !== stamp) date.textContent = stamp
    if (label.textContent !== name) label.textContent = name
    const estimated = weight > 0 && sample.value !== null
    if (badge.hidden === estimated) badge.hidden = !estimated
    moveCursor(sample.position, weight ? null : sample.value)
    const realDay = left.metadata.selected_time.slice(0, 10)
    if (scoredDay !== realDay) {
      scoredDay = realDay
      showComparison(data, realDay)
    }
  }
  drawChart(data, aligned, () => {
    if (frame) renderCurrent?.(frame)
  })
}
function showComparison(data: Series, day: string) {
  const c = data.comparison
  el('comparison').hidden = !c
  if (!c) return
  const scores = c.daily[day]
  el('run').textContent = runLabel(c) + ' · ' + scores.start.slice(5) + ' 至 ' + day.slice(5)
  el('run').title = '当前日期及此前七天的预报与同日源场对比'
  el('pairCount').textContent = scores.count ? '有效配对 ' + scores.count + ' 组' : '暂无有效配对 · 0 组'
  for (const id of ['mae', 'rmse'] as const) {
    const value = el(id)
    value.textContent = scores[id] !== null ? scores[id].toFixed(3) : '—'
    value.nextElementSibling!.textContent = unitLabel(scores.units ?? data.units ?? '')
  }
  const rows = el<HTMLTableSectionElement>('rows')
  rows.replaceChildren()
  for (const row of c.rows) {
    const valid = row.time.slice(0, 10)
    if (valid < scores.start || valid > day) continue
    const tr = rows.insertRow()
    const t = tr.insertCell()
    t.textContent = row.time.slice(5, 16).replace('T', ' ')
    t.title = row.time + ' · ' + unitLabel(row.units)
    for (const value of [row.prediction, row.reference]) {
      const cell = tr.insertCell()
      cell.textContent = value === null ? '—' : value.toFixed(3)
    }
    const error = tr.insertCell()
    if (!row.available_at || !row.on_time) {
      const badge = document.createElement('span')
      badge.textContent = row.available_at ? '迟发' : '缺层'
      error.append(badge)
    } else
      error.textContent =
        row.error === null || row.units !== scores.units
          ? '—'
          : row.error.toFixed(3).replace(/^-0\.000$/, '0.000')
  }
}
