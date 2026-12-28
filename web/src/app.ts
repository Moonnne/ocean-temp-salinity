import type { MapOverlay } from './ui/workbench'
import { nextTick } from 'vue'
import { useControls } from './stores/controls'
import { useLayers } from './ui/layers'
import { loadPlaces } from './map/placeNames'
import { loadAtlas } from './map/atlas'
import { createMap } from './map/viewport'
import * as api from './data/api'
import { discover, forecastsChanged } from './data/catalog'
import { styles, unitLabel } from './ui/format'
import { element as el, button } from './ui/dom'
import { presentation, status, toast } from './ui/display'
import type { Dataset, Meta, Forecast, Mode, Scene, Provider } from './data/types'
import { readPrefs, savePrefs } from './data/preferences'
import { loadPalettes } from './palette'
import { playbackWindow, Timeline } from './data/timeline'
import { setTime, transport } from './ui/dock'
import { usePoint } from './analysis/points'
import { useCatalog } from './stores/catalog'

const prefs = readPrefs()
let point: ReturnType<typeof usePoint>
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
    ui.retry = true
    return
  }
  ui.bootMessage = message
  ui.empty = true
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
    void point.load(
      scene.left.metadata,
      timeline.depth,
      pinned,
      ui.base,
      ui.mode === 'source' ? undefined : ui.forecast,
    )
  else point.clear()
}
function show(next: Scene | undefined, i: number, note = '') {
  const changed = scene?.left !== next?.left
  scene = next
  point.follow(scene)
  ui.retry = false
  if (!scene) {
    ui.depths = []
    if (timeline.seq.times[i]) setTime(timeline.seq, i, 0)
    if (note) bootError(note)
    point.clear()
    ui.depthReady = false
    draw()
    return
  }
  const { left, weight } = scene,
    m = left.metadata
  if (!weight && changed) {
    const { factor } = left
    ui.rawTitle = factor === 1 ? '显示原生 1×1 网格' : '当前为 3×3 面积加权均值，放大后可查看原生格点'
    const grid = m.width === 4320 ? '1/12°' : m.width + ' × ' + m.height
    ui.gridInfo = grid + ' · EPSG:4326 · ' + factor + '×' + factor + (factor === 1 ? '' : ' 面积加权均值')
  }
  setTime(timeline.seq, i, weight)
  if (changed) {
    ui.depthReady = true
    ui.depths = m.depths_m
    ui.depthIndex = left.depthIndex
    ui.wanted = timeline.depth
    ui.unit = unitLabel(m.units || '单位未提供')
    ui.variable = styles[m.variable]?.label ?? m.variable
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
  point.clear()
  draw()
  ui.depthReady = false
  ui.retry = false
  timeline.seek(index)
}
function layerBusy(busy: boolean) {
  ui.busy = busy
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
  ui.retry = false
  scene = undefined
  point.clear()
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
  if (open && el('stage').clientWidth < 1000) {
    toggleManage(false)
    if (map.point()) unpin()
  }
  ui.options = open
  draw()
}
export function unpin() {
  map.clear()
  save()
  point.clear()
  draw()
}
export function toggleManage(open: boolean) {
  if (open) {
    if (el('stage').clientWidth < 1000) panel(false)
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
export function retryFrame() {
  const active = catalog.find()
  if (active) void choose(active, false, catalog.ready)
}
export function startUpload() {
  toggleManage(true)
  void nextTick(() => button('uploadDataset').focus())
}
export function navigate(step: -1 | 0 | 1) {
  map?.navigate(step)
}
function bind(signal: AbortSignal, overlay: MapOverlay) {
  layers = useLayers()
  const stopLayers = layers.initialize(prefs, () => {
    draw()
    save()
  })
  map = createMap(
    prefs,
    {
      overlay,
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
        if (el('stage').clientWidth < 1000) panel(false)
        save()
        queryPoint()
      },
    },
    signal,
  )
  presentation(
    signal,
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
  let wide = el('stage').clientWidth >= 1000
  const sizes = new ResizeObserver(([entry]) => {
    const next = entry.contentRect.width >= 1000
    if (wide && !next) panel(false)
    wide = next
  })
  sizes.observe(el('stage'))
  signal.addEventListener('abort', () => sizes.disconnect(), { once: true })
  function suspend() {
    metadataRequest?.abort()
    clearTimeout(timer)
    player.cancel()
    timeline.stop()
    point.clear()
  }
  signal.addEventListener(
    'abort',
    () => {
      ++loading
      suspend()
      stopLayers()
      map.dispose()
      scene = undefined
    },
    { once: true },
  )
  window.addEventListener('pagehide', suspend, { signal })
  window.addEventListener(
    'pageshow',
    (e) => {
      if (!e.persisted) return
      if (!catalog.ready) {
        location.reload()
        return
      }
      timeline.reload()
      queryPoint()
    },
    { signal },
  )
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

export async function init(signal: AbortSignal, overlay: MapOverlay) {
  catalog = useCatalog()
  ui = useControls()
  point = usePoint()
  ui.dockClosed = prefs.dockClosed === true
  ui.depthClosed = prefs.depthClosed === true
  await Promise.all([loadAtlas(), loadPalettes()])

  if (signal.aborted) return
  bind(signal, overlay)
  if (el('stage').clientWidth <= 760 || innerHeight < 580) panel(false)
  void loadPlaces()
    .then(() => {
      if (!signal.aborted) draw()
    })
    .catch(() => {
      if (!signal.aborted) notice('地名加载失败')
    })
  status('正在读取数据目录…')
  const directory = await discover()
  if (signal.aborted) return
  catalog.directory = directory
  if (!catalog.directory.entries.length) {
    status('')
    ui.empty = true
    document.body.classList.add('noData')
    return
  }
  await choose(catalog.find(prefs.dataset) ?? catalog.directory.entries[0], true)
  if (signal.aborted) return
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
  const task = setInterval(poll, interval)
  signal.addEventListener('abort', () => clearInterval(task), { once: true })
  document.addEventListener('visibilitychange', poll, { signal })
}
