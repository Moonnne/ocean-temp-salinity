import { depthRail } from './ui/workbench'
import { layerControls } from './ui/layers'
import { loadPlaces } from './map/placeNames'
import { loadAtlas } from './map/atlas'
import { createMap } from './map/viewport'
import { bindUpload, manage } from './ui/management'
import * as api from './data/api'
import { discover, forecastsChanged, type Directory } from './data/catalog'
import { utcDay, styles, unitLabel, methodLabel } from './ui/format'
import { element as el, input, button, select, options } from './ui/dom'
import { presentation, status, toast } from './ui/display'
import type { Dataset, Meta, Forecast, Mode, Scene, Provider } from './data/types'
import { readPrefs, savePrefs } from './data/preferences'
import { loadPalettes } from './palette'
import { playbackWindow, Timeline } from './data/timeline'
import { labels, buildDock, setTime, providerButtons, playState, bindTransport } from './ui/dock'
import { bindPoints, clearPoint, loadPoint, followFrame } from './analysis/points'
import { icon } from './ui/icons'

const prefs = readPrefs()
let updateRail: ReturnType<typeof depthRail>
let directory: Directory, metadataRequest: AbortController | undefined
let forecasts: Forecast[] = [],
  forecast: Forecast | undefined,
  source: Meta | undefined
let dataset = '',
  scene: Scene | undefined,
  mode: Mode = 'source'
let timer = 0,
  loading = 0
let cancelDrag = () => {}
let ready = false
let lastNote = '',
  resume = false
let baseDate = utcDay()
const frameTime = () => timeline.seq.times[timeline.index]
let map: ReturnType<typeof createMap>, layers: ReturnType<typeof layerControls>
const draw = () => map.draw()
const timeline = new Timeline(() => map.viewport(), show, status, playState)
export function bootError(message: string) {
  if (!document.body.classList.contains('boot')) {
    notice(message)
    button('retryFrame').hidden = false
    return
  }
  const retry = button('startUpload')
  el('empty').querySelector('h2')!.textContent = '地图加载失败'
  el('empty').querySelector('p')!.textContent = message + '，请检查数据服务连接。'
  retry.textContent = '重新加载'
  retry.onclick = () => location.reload()
  el('empty').hidden = false
  document.body.classList.add('noData')
  status('')
}
function notice(s = '') {
  if (s && s !== lastNote) toast(s)
  lastNote = s
}
function save() {
  if (!ready || !scene) return
  savePrefs({
    dataset,
    colorDataset: dataset,
    ...map.preferences(),
    ...layers.preferences(),
    mode: directory.warning ? prefs.mode : mode,
    depth: timeline.depth,
    forecastId: directory.warning ? prefs.forecastId : forecast?.forecast_id,
  })
}
function queryPoint() {
  const pinned = map.point()
  if (pinned && scene && scene.left.depthIndex >= 0 && el('management').hidden)
    loadPoint(scene.left.metadata, timeline.depth, pinned, baseDate, mode === 'source' ? undefined : forecast)
  else clearPoint()
}
function show(next: Scene | undefined, i: number, note = '') {
  const changed = scene?.left !== next?.left
  scene = next
  followFrame(scene)
  button('retryFrame').hidden = true
  if (!scene) {
    el('rail').hidden = true
    if (timeline.seq.times[i]) setTime(timeline.seq, i, 0)
    if (note) bootError(note)
    clearPoint()
    select('depth').disabled = true
    draw()
    return
  }
  const { left, weight } = scene,
    m = left.metadata
  if (!weight && changed) {
    const { factor } = left
    button('raw').title = factor === 1 ? '显示原生 1×1 网格' : '当前为 3×3 面积加权均值，放大后可查看原生格点'
    const grid = m.width === 4320 ? '1/12°' : m.width + ' × ' + m.height
    el('layerInfo').textContent =
      grid + ' · EPSG:4326 · ' + factor + '×' + factor + (factor === 1 ? '' : ' 面积加权均值')
  }
  setTime(timeline.seq, i, weight)
  if (changed) {
    const choices: [string, string][] = m.depths_m.map((z, i) => [String(i), z.toFixed(3) + ' m'])
    if (left.depthIndex < 0) choices.push(['-1', timeline.depth.toFixed(3) + ' m · 缺层'])
    el('rail').inert = false
    select('depth').disabled = false
    options('depth', choices, String(left.depthIndex))
    m.depths_m.forEach((z, j) => (select('depth').options[j].dataset.metres = String(z)))
    updateRail(m.depths_m, left.depthIndex)
    el('unit').textContent = unitLabel(m.units || '单位未提供')
    el('variable').textContent = styles[m.variable]?.label ?? m.variable
    save()
    queryPoint()
  }
  notice(left.depthIndex < 0 ? '所选深度缺层' : note)
  draw()
}
function selectRun(provider: Provider, preferred?: Forecast, methodName?: string) {
  const runs = forecasts.filter((b) => b.provider === provider)
  const method = options(
    'method',
    Array.from(new Set(runs.map((b) => b.method)), (m) => [m, methodLabel(provider, m)]),
    methodName ?? preferred?.method ?? forecast?.method,
  )
  const choices = runs.filter((b) => b.method === method)
  forecast = choices.find((b) => b.forecast_id === preferred?.forecast_id) ?? choices[0]
}
function restart(wanted?: string, depth = timeline.depth) {
  clearTimeout(timer)
  cancelDrag()
  resume = false
  providerButtons(forecasts, forecast?.provider, mode, (p) => {
    const time = frameTime()
    selectRun(p)
    restart(time)
  })
  const selected = playbackWindow(source, forecast, mode, baseDate, wanted)
  const { seq, index } = selected
  if (selected.baseDate !== baseDate) toast('所选窗口无数据，已定位到 ' + selected.baseDate)
  baseDate = selected.baseDate
  const calendar = input('date')
  calendar.min = selected.min
  calendar.max = selected.max
  const future = seq.times.length - seq.split
  el('coverage').textContent = [
    seq.split ? '源场 ' + seq.split + ' 帧' : '',
    mode === 'source' ? (forecasts.length ? '' : '暂无已发布预报') : '预报 ' + future + ' 帧',
    mode === 'combined' && !future ? '切换至仅预报可查看重叠日期' : '',
  ]
    .filter(Boolean)
    .join(' · ')
  timeline.configure(dataset, seq, source, depth)
  buildDock(seq, index, baseDate)
  scene = undefined
  clearPoint()
  draw()
  el('rail').inert = true
  button('retryFrame').hidden = true
  timeline.seek(index)
}
function layerBusy(busy: boolean) {
  el('dock').ariaBusy = String(busy)
  el('dock').inert = busy || document.body.classList.contains('dockClosed')
  select('method').disabled = select('mode').disabled = button('present').disabled = busy
  el('rail').inert = select('depth').disabled = true
}
async function choose(ds: Dataset, initial = false, refresh = false) {
  const id = ++loading,
    oldTime = initial ? undefined : frameTime(),
    depth = initial ? prefs.depth : timeline.depth
  metadataRequest?.abort()
  const controller = (metadataRequest = new AbortController())
  ready = false
  resume = false
  timeline.stop()
  clearTimeout(timer)
  cancelDrag()
  layerBusy(true)
  button('retryFrame').hidden = true
  scene = undefined
  clearPoint()
  draw()
  notice()
  status('正在读取图层…')
  dataset = ds.dataset_id
  for (const btn of el('dataset').querySelectorAll('button')) btn.ariaPressed = String(btn.value === dataset)
  const oldProvider = forecast?.provider
  forecasts = directory.forecasts.filter((b) => b.dataset_id === dataset)
  const saved = forecasts.find((b) => b.forecast_id === (initial ? prefs.forecastId : forecast?.forecast_id))
  const preferred =
    saved ??
    forecasts.find((b) => b.provider === oldProvider) ??
    forecasts.find((b) => b.provider === 'copernicus') ??
    forecasts[0]
  forecast = undefined
  if (preferred) selectRun(preferred.provider, preferred)
  try {
    const hasSource = directory.sources.some((s) => s.dataset_id === dataset)
    const result = hasSource ? await api.metadata(dataset, undefined, controller.signal) : undefined
    if (id !== loading) return
    source = result
    const modes: [string, string][] = []
    if (source && forecast) modes.push(['combined', '源场 + 预报'])
    if (source) modes.push(['source', '仅源场'])
    if (forecast) modes.push(['forecast', '仅预报'])
    mode = options('mode', modes, initial ? prefs.mode : mode) as Mode
    if (!refresh) layers.resetColors(ds, initial)
    ready = true
    layerBusy(false)
    restart(oldTime, depth ?? NaN)
    if (initial && prefs.forecastId && !saved && prefs.colorDataset === dataset)
      updateHint('原预报不可用，请核对当前来源')
  } catch (e) {
    if (id === loading) {
      status('')
      el('rail').hidden = true
      bootError((e as Error).message)
    }
  }
}
function updateHint(text: string) {
  const btn = button('refresh')
  btn.title = text
  btn.classList.add('update')
  button('manage').title = text
  button('manage').classList.add('update')
  notice(text)
}
function panel(open: boolean) {
  el('options').hidden = !open
  button('layerToggle').hidden = open
  button('layerToggle').ariaExpanded = String(open)
  draw()
}
function schedule() {
  if (!ready || timeline.index < 0) return
  resume = resume || timeline.playing
  timeline.stop()
  clearTimeout(timer)
  timer = window.setTimeout(() => {
    timeline.playing = resume
    resume = false
    timeline.reload()
  }, 90)
}
function bind() {
  button('retryFrame').onclick = () => {
    const active = directory.entries.find((d) => d.dataset_id === dataset)
    if (active) void choose(active, false, ready)
  }
  const unpin = () => {
    map.clear()
    save()
    clearPoint()
    draw()
  }
  const toggleManage = (open: boolean) => {
    if (open) {
      void bindUpload()
      if (innerWidth < 1000) panel(false)
      if (map.point()) unpin()
    }
    manage(open)
    draw()
  }
  layers = layerControls(prefs, () => {
    draw()
    save()
  })
  map = createMap(prefs, {
    scene: () => scene,
    colors: layers.current,
    save,
    onMoveStart() {
      // Stop pending viewport reloads and pause an active blend until moveend.
      clearTimeout(timer)
      if (timeline.playing) {
        resume = true
        timeline.stop()
      }
    },
    onMove() {
      save()
      schedule()
    },
    onResize() {
      schedule()
      labels(timeline.seq, timeline.index)
    },
    onPick() {
      toggleManage(false)
      if (innerWidth < 1000) panel(false)
      save()
      queryPoint()
    },
  })
  button('clear').onclick = unpin
  button('layerToggle').onclick = () => {
    if (innerWidth < 1000) {
      toggleManage(false)
      if (map.point()) unpin()
    }
    panel(true)
  }
  button('close').onclick = () => panel(false)
  button('manage').onclick = () => toggleManage(el('management').hidden)
  button('closeManage').onclick = () => toggleManage(false)
  button('info').onclick = () => {
    const details = el('layerInfo')
    details.hidden = !details.hidden
    button('info').ariaExpanded = String(!details.hidden)
    button('info').title = details.hidden ? '图层详情' : '收起详情'
  }
  button('startUpload').onclick = () => {
    toggleManage(true)
    select('uploadDataset').focus()
  }
  button('reset').onclick = () => {
    savePrefs()
    location.reload()
  }
  button('refresh').onclick = () => {
    save()
    location.reload()
  }
  select('mode').onchange = () => {
    mode = select('mode').value as Mode
    restart(frameTime())
  }
  select('method').onchange = () => {
    if (forecast) {
      selectRun(forecast.provider, undefined, select('method').value)
      restart(frameTime())
    }
  }
  select('depth').onchange = () => {
    if (!ready || select('depth').disabled) return
    const depth = select('depth').selectedOptions[0]?.dataset.metres
    if (!depth) return
    const depthM = Number(depth)
    if (Number.isFinite(depthM)) restart(frameTime(), depthM)
  }
  const calendar = input('date')
  calendar.onchange = () => {
    if (!ready || !calendar.value || !calendar.validity.valid) {
      calendar.value = baseDate
      return
    }
    baseDate = calendar.value
    restart()
  }
  calendar.onblur = () => {
    if (!calendar.value || !calendar.validity.valid) calendar.value = baseDate
  }
  const { cancelScrub } = bindTransport(
    timeline,
    () => ready,
    () => {
      clearTimeout(timer)
      resume = false
    },
  )
  cancelDrag = cancelScrub
  presentation(
    () => {
      toggleManage(false)
      labels(timeline.seq, timeline.index)
      draw()
    },
    () => {
      if (map.point()) unpin()
      else if (!el('management').hidden) toggleManage(false)
      else panel(false)
    },
  )
  const narrow = matchMedia('(max-width:999px)')
  narrow.addEventListener('change', (e) => {
    if (e.matches) panel(false)
  })
  window.addEventListener('pagehide', () => {
    metadataRequest?.abort()
    clearTimeout(timer)
    cancelDrag()
    timeline.stop()
    clearPoint()
  })
  window.addEventListener('pageshow', (e) => {
    if (!e.persisted) return
    if (!ready) {
      location.reload()
      return
    }
    timeline.reload()
    queryPoint()
  })
}
function renderDatasets() {
  const buttons = directory.entries.map((ds) => {
    const btn = document.createElement('button')
    btn.value = ds.dataset_id
    btn.ariaPressed = String(dataset === ds.dataset_id)
    btn.innerHTML = icon(styles[ds.variable]?.icon ?? 'layers')
    const name = styles[ds.variable]?.label ?? ds.variable
    btn.append(name)
    btn.title = '显示' + name
    btn.onclick = () => {
      if (dataset !== ds.dataset_id || !ready) void choose(ds)
    }
    return btn
  })
  el('dataset').replaceChildren(...buttons)
}

let checking = false
async function refreshDirectory() {
  if (document.hidden || checking || !ready || timeline.playing) return
  const token = loading
  checking = true
  try {
    const latest = await discover(directory)
    if (token !== loading || !ready || timeline.playing) return
    const hasSource = latest.sources.some((d) => d.dataset_id === dataset)
    const current =
      source && hasSource && !latest.warning && latest.sources !== directory.sources
        ? await api.metadata(dataset, new URLSearchParams({ include_grid: 'false' }))
        : undefined
    if (token !== loading || !ready || timeline.playing) return
    if (!latest.entries.length) {
      updateHint('暂无可用数据，请刷新目录')
      return
    }
    const changed =
      forecastsChanged(directory, latest, dataset) ||
      !!source !== hasSource ||
      (current && (current.version !== source?.version || current.times.join() !== source?.times.join()))
    const active = latest.entries.find((d) => d.dataset_id === dataset)
    const buttonsChanged =
      latest.entries.map((d) => d.dataset_id).join() !== directory.entries.map((d) => d.dataset_id).join()
    const recovered = directory.warning && !latest.warning
    directory = latest
    if (buttonsChanged) renderDatasets()
    if (latest.warning) notice(latest.warning)
    if (!changed && active && !recovered) return
    const time = frameTime()
    if (recovered)
      mode = (['combined', 'forecast', 'source'].includes(prefs.mode ?? '') ? prefs.mode : 'combined') as Mode
    await choose(active ?? latest.entries[0], false, !!active)
    if (time && !timeline.seq.times.includes(time)) updateHint('所选日期已移出预报窗口')
  } catch {
    updateHint('数据目录暂不可用')
  } finally {
    checking = false
  }
}

export async function init() {
  await Promise.all([loadAtlas(), loadPalettes()])
  updateRail = depthRail()
  bindPoints()
  bind()
  if (innerWidth <= 760 || innerHeight < 580) panel(false)
  void loadPlaces()
    .then(draw)
    .catch(() => notice('地名加载失败'))
  status('正在读取数据目录…')
  directory = await discover()
  if (!directory.entries.length) {
    status('')
    el('empty').hidden = false
    document.body.classList.add('noData')
    return
  }
  renderDatasets()
  await choose(directory.entries.find((d) => d.dataset_id === prefs.dataset) ?? directory.entries[0], true)
  if (directory.warning) notice(directory.warning)
  const interval = 5 * 60_000
  let lastCheck = Date.now()
  function poll() {
    if (document.hidden || checking || !ready || timeline.playing || Date.now() - lastCheck < interval) return
    lastCheck = Date.now()
    void refreshDirectory()
  }
  setInterval(poll, interval)
  document.addEventListener('visibilitychange', poll)
}
