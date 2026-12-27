import { nextTick } from 'vue'
import { useControls } from './stores/controls'
import { useLayers } from './ui/layers'
import { loadPlaces } from './map/placeNames'
import { loadAtlas } from './map/atlas'
import { createMap } from './map/viewport'
import * as api from './data/api'
import { discover, forecastsChanged } from './data/catalog'
import { styles, unitLabel } from './ui/format'
import { element as el, button, select } from './ui/dom'
import { presentation, status, toast } from './ui/display'
import type { Dataset, Meta, Forecast, Mode, Scene, Provider } from './data/types'
import { readPrefs, savePrefs } from './data/preferences'
import { loadPalettes } from './palette'
import { playbackWindow, Timeline } from './data/timeline'
import { setTime, transport } from './ui/dock'
import { bindPoints, clearPoint, loadPoint, followFrame } from './analysis/points'
import { useCatalog } from './stores/catalog'

const prefs = readPrefs()
let ui: ReturnType<typeof useControls>
let catalog: ReturnType<typeof useCatalog>
let metadataRequest: AbortController | undefined
let source: Meta | undefined, scene: Scene | undefined
let timer = 0,
  loading = 0
let lastNote = '',
  resume = false
const frameTime = () => timeline.seq.times[timeline.index]
let map: ReturnType<typeof createMap>, layers: ReturnType<typeof useLayers>
const draw = () => map.draw()
const timeline = new Timeline(
  () => map.viewport(),
  show,
  status,
  (playing) => {
    ui.playing = playing
  },
)
export const player = transport(timeline, () => {
  clearTimeout(timer)
  resume = false
})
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
  if (!catalog.ready || !scene) return
  savePrefs({
    dataset: catalog.dataset,
    colorDataset: catalog.dataset,
    ...map.preferences(),
    dockClosed: ui.dockClosed,
    depthClosed: ui.depthClosed,
    ...layers.preferences(),
    mode: catalog.directory.warning ? prefs.mode : ui.mode,
    depth: timeline.depth,
    forecastId: catalog.directory.warning ? prefs.forecastId : ui.forecast?.forecast_id,
  })
}
function queryPoint() {
  const pinned = map.point()
  if (pinned && scene && scene.left.depthIndex >= 0 && !ui.management)
    loadPoint(
      scene.left.metadata,
      timeline.depth,
      pinned,
      ui.base,
      ui.mode === 'source' ? undefined : ui.forecast,
    )
  else clearPoint()
}
function show(next: Scene | undefined, i: number, note = '') {
  const changed = scene?.left !== next?.left
  scene = next
  followFrame(scene)
  button('retryFrame').hidden = true
  if (!scene) {
    ui.depths = []
    if (timeline.seq.times[i]) setTime(timeline.seq, i, 0)
    if (note) bootError(note)
    clearPoint()
    ui.depthReady = false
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
    ui.depthReady = true
    ui.depths = m.depths_m
    ui.depthIndex = left.depthIndex
    ui.wanted = timeline.depth
    el('unit').textContent = unitLabel(m.units || '单位未提供')
    el('variable').textContent = styles[m.variable]?.label ?? m.variable
    save()
    queryPoint()
  }
  notice(left.depthIndex < 0 ? '所选深度缺层' : note)
  draw()
}
function selectRun(provider: Provider, preferred?: Forecast, methodName?: string) {
  const runs = catalog.forecasts.filter((b) => b.provider === provider)
  const method = methodName ?? preferred?.method ?? ui.forecast?.method
  ui.forecast =
    runs.find((r) => r.forecast_id === preferred?.forecast_id) ??
    runs.find((r) => r.method === method) ??
    runs[0]
}
export function chooseProvider(provider: Provider, method?: string) {
  if (!catalog.ready) return
  selectRun(provider, undefined, method)
  restart(frameTime())
}
export function chooseMode(value: Mode) {
  if (!catalog.ready) return
  ui.mode = value
  restart(frameTime())
}
export function toggleDock() {
  ui.dockClosed = !ui.dockClosed
  map.setDockClosed(ui.dockClosed)
}
export function toggleDepth() {
  ui.depthClosed = !ui.depthClosed
  save()
}
export function chooseDepth(index: number) {
  const z = ui.depths[index]
  if (catalog.ready && ui.depthReady && Number.isFinite(z) && index !== ui.depthIndex) restart(frameTime(), z)
}
export function chooseDate(value: string) {
  if (!catalog.ready) return
  ui.base = value
  restart()
}
function restart(wanted?: string, depth = timeline.depth) {
  clearTimeout(timer)
  player.cancel()
  resume = false
  if (ui.forecast) document.body.style.setProperty('--tone', 'var(--' + ui.forecast.provider + ')')
  const selected = playbackWindow(source, ui.forecast, ui.mode, ui.base, wanted)
  const { seq, index } = selected
  if (selected.baseDate !== ui.base) toast('所选窗口无数据，已定位到 ' + selected.baseDate)
  ui.base = selected.baseDate
  ui.min = selected.min
  ui.max = selected.max
  ui.seq = seq
  ui.index = index
  ui.clock = '—'
  ui.kind = '缺测'
  if (index >= 0) setTime(seq, index, 0)
  timeline.configure(catalog.dataset, seq, source, depth)

  scene = undefined
  clearPoint()
  draw()
  ui.depthReady = false
  button('retryFrame').hidden = true
  timeline.seek(index)
}
function layerBusy(busy: boolean) {
  ui.busy = busy
  button('present').disabled = busy
  ui.depthReady = false
}
async function choose(ds: Dataset, initial = false, refresh = false) {
  const id = ++loading,
    oldTime = initial ? undefined : frameTime(),
    depth = initial ? prefs.depth : timeline.depth
  metadataRequest?.abort()
  const controller = (metadataRequest = new AbortController())
  catalog.ready = false
  resume = false
  timeline.stop()
  clearTimeout(timer)
  player.cancel()
  layerBusy(true)
  button('retryFrame').hidden = true
  scene = undefined
  clearPoint()
  draw()
  notice()
  status('正在读取图层…')
  catalog.dataset = ds.dataset_id
  const oldProvider = ui.forecast?.provider
  const saved = catalog.forecasts.find(
    (b) => b.forecast_id === (initial ? prefs.forecastId : ui.forecast?.forecast_id),
  )
  const preferred =
    saved ??
    catalog.forecasts.find((b) => b.provider === oldProvider) ??
    catalog.forecasts.find((b) => b.provider === 'copernicus') ??
    catalog.forecasts[0]
  ui.forecast = undefined
  if (preferred) selectRun(preferred.provider, preferred)
  try {
    const hasSource = catalog.hasSource()
    const result = hasSource ? await api.metadata(catalog.dataset, undefined, controller.signal) : undefined
    if (id !== loading) return
    source = result
    const modes: [Mode, string][] = []
    if (source && ui.forecast) modes.push(['combined', '源场 + 预报'])
    if (source) modes.push(['source', '仅源场'])
    if (ui.forecast) modes.push(['forecast', '仅预报'])
    ui.modes = modes
    ui.mode = modes.find(([v]) => v === (initial ? prefs.mode : ui.mode))?.[0] ?? modes[0]?.[0] ?? 'source'
    if (!refresh) layers.resetColors(ds, initial ? prefs : undefined)
    catalog.ready = true
    layerBusy(false)
    restart(oldTime, depth ?? NaN)
    if (initial && prefs.forecastId && !saved && prefs.colorDataset === catalog.dataset)
      updateHint('原预报不可用，请核对当前来源')
  } catch (e) {
    if (id === loading) {
      status('')
      ui.depths = []
      bootError((e as Error).message)
    }
  }
}
function updateHint(text: string) {
  ui.hint = text
  notice(text)
}
export function panel(open: boolean) {
  if (open && innerWidth < 1000) {
    toggleManage(false)
    if (map.point()) unpin()
  }
  ui.options = open
  draw()
}
function unpin() {
  map.clear()
  save()
  clearPoint()
  draw()
}
export function toggleManage(open: boolean) {
  if (open) {
    if (innerWidth < 1000) panel(false)
    if (map.point()) unpin()
  }
  ui.management = open
  if (open)
    void nextTick(() => {
      el('management').scrollTop = 0
    })
  draw()
}
export function reload(reset: boolean) {
  if (reset) savePrefs()
  else save()
  location.reload()
}
function schedule() {
  if (!catalog.ready || timeline.index < 0) return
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
    const active = catalog.find()
    if (active) void choose(active, false, catalog.ready)
  }
  layers = useLayers()
  layers.initialize(prefs, () => {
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
    },
    onPick() {
      toggleManage(false)
      if (innerWidth < 1000) panel(false)
      save()
      queryPoint()
    },
  })
  button('clear').onclick = unpin
  button('startUpload').onclick = () => {
    toggleManage(true)
    void nextTick(() => select('uploadDataset').focus())
  }
  presentation(
    () => {
      toggleManage(false)

      draw()
    },
    () => {
      if (map.point()) unpin()
      else if (ui.management) toggleManage(false)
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
    player.cancel()
    timeline.stop()
    clearPoint()
  })
  window.addEventListener('pageshow', (e) => {
    if (!e.persisted) return
    if (!catalog.ready) {
      location.reload()
      return
    }
    timeline.reload()
    queryPoint()
  })
}
export function selectDataset(ds: Dataset) {
  if (catalog.dataset !== ds.dataset_id || !catalog.ready) void choose(ds)
}

export function redrawTheme() {
  map?.draw()
}

let checking = false
async function refreshDirectory() {
  if (document.hidden || checking || !catalog.ready || timeline.playing) return
  const token = loading
  checking = true
  try {
    const latest = await discover(catalog.directory)
    if (token !== loading || !catalog.ready || timeline.playing) return
    const hasSource = catalog.hasSource(latest)
    const current =
      source && hasSource && !latest.warning && latest.sources !== catalog.directory.sources
        ? await api.metadata(catalog.dataset, new URLSearchParams({ include_grid: 'false' }))
        : undefined
    if (token !== loading || !catalog.ready || timeline.playing) return
    if (!latest.entries.length) {
      updateHint('暂无可用数据，请刷新目录')
      return
    }
    const changed =
      forecastsChanged(catalog.directory, latest, catalog.dataset) ||
      !!source !== hasSource ||
      (current && (current.version !== source?.version || current.times.join() !== source?.times.join()))
    const active = catalog.find(catalog.dataset, latest)
    const recovered = catalog.directory.warning && !latest.warning
    catalog.directory = latest
    if (latest.warning) notice(latest.warning)
    if (!changed && active && !recovered) return
    const time = frameTime()
    if (recovered)
      ui.mode = (
        ['combined', 'forecast', 'source'].includes(prefs.mode ?? '') ? prefs.mode : 'combined'
      ) as Mode
    await choose(active ?? latest.entries[0], false, !!active)
    if (time && !timeline.seq.times.includes(time)) updateHint('所选日期已移出预报窗口')
  } catch {
    updateHint('数据目录暂不可用')
  } finally {
    checking = false
  }
}

export async function init() {
  catalog = useCatalog()
  ui = useControls()
  ui.dockClosed = prefs.dockClosed === true
  ui.depthClosed = prefs.depthClosed === true
  await Promise.all([loadAtlas(), loadPalettes()])

  bindPoints()
  bind()
  if (innerWidth <= 760 || innerHeight < 580) panel(false)
  void loadPlaces()
    .then(draw)
    .catch(() => notice('地名加载失败'))
  status('正在读取数据目录…')
  catalog.directory = await discover()
  if (!catalog.directory.entries.length) {
    status('')
    el('empty').hidden = false
    document.body.classList.add('noData')
    return
  }
  await choose(catalog.find(prefs.dataset) ?? catalog.directory.entries[0], true)
  if (catalog.directory.warning) notice(catalog.directory.warning)
  const interval = 5 * 60_000
  let lastCheck = Date.now()
  function poll() {
    if (
      document.hidden ||
      checking ||
      !catalog.ready ||
      timeline.playing ||
      Date.now() - lastCheck < interval
    )
      return
    lastCheck = Date.now()
    void refreshDirectory()
  }
  setInterval(poll, interval)
  document.addEventListener('visibilitychange', poll)
}
