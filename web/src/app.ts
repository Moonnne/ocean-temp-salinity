import type { MapOverlay } from './ui/workbench'
import type { MapContext, Target } from './data/attachments'
import { bounds } from './map/world'
import { TileLoader } from './map/tiles'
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
  revision++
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
export function chooseDepth(index: number) {
  const z = ui.depths[index]
  if (catalog.ready && ui.depthReady && Number.isFinite(z) && index !== ui.depthIndex) restart(frameTime(), z)
}
export function chooseDate(value: string) {
  if (!catalog.ready) return
  ui.base = value
  restart()
}
function availableModes() {
  const modes: [Mode, string][] = []
  if (source && ui.forecast) modes.push(['combined', '源场 + 预报'])
  if (source) modes.push(['source', '仅源场'])
  if (ui.forecast) modes.push(['forecast', '仅预报'])
  return modes
}
function restart(wanted?: string, depth = timeline.depth, prepared?: Scene['left'], autoplay = false) {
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
  if (prepared) timeline.present(index, prepared)
  else timeline.seek(index, autoplay)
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
    const modes = availableModes()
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
  if (open && el('workspace').clientWidth < 1000) {
    toggleManage(false)
    if (map.point()) unpin()
  }
  ui.options = open
  draw()
}
export function unpin() {
  revision++
  map.clear()
  save()
  point.clear()
  draw()
}
export function toggleManage(open: boolean) {
  if (open) {
    if (el('workspace').clientWidth < 1000) panel(false)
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
        if (placed && placed === camera()) {
          placed = ''
          return
        }
        placed = ''
        schedule()
      },
      onResize() {
        schedule()
      },
      onPick() {
        revision++
        toggleManage(false)
        if (el('workspace').clientWidth < 1000) panel(false)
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
  let wide = el('workspace').clientWidth >= 1000
  const sizes = new ResizeObserver(([entry]) => {
    const next = entry.contentRect.width >= 1000
    if (wide && !next && (ui.management || map.point())) panel(false)
    else draw()
    wide = next
  })
  sizes.observe(el('workspace'))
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

export function redrawOverlays() {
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
  await Promise.all([loadAtlas(), loadPalettes()])

  if (signal.aborted) return
  bind(signal, overlay)
  if (el('workspace').clientWidth <= 760 || innerHeight < 580) panel(false)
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

// Prepare one exact frame off-screen. A stale request cannot replace a newer user selection.
let revision = 0,
  placed = ''
const camera = () => JSON.stringify(map.viewport())
export function mapKey(includeCamera = true) {
  if (!map || !catalog?.ready || !scene || (includeCamera && map.moving())) return ''
  return JSON.stringify([
    includeCamera ? camera() : null,
    map.point(),
    catalog.dataset,
    ui.mode,
    ui.base,
    ui.forecast?.forecast_id,
    timeline.playing ? null : scene.left.metadata.version,
    timeline.playing ? null : frameTime(),
    timeline.depth,
    timeline.playing,
    timeline.playing ? null : ui.index,
    loading,
    ui.options,
    ui.management,
    layers.low,
    layers.high,
    layers.steps,
    layers.palette,
    revision,
  ])
}
export function freezeMap(message: string, request_id: string): MapContext | undefined {
  const frame = scene?.left
  if (!frame || !catalog.ready || frame.depthIndex < 0) return
  const meta = frame.metadata
  return {
    version: 1,
    request_id,
    revision,
    dataset_id: meta.dataset_id,
    day: meta.selected_time.slice(0, 10),
    base_date: ui.base,
    depth_m: meta.depths_m[frame.depthIndex],
    forecast_id: meta.forecast_id,
    point: map.point(),
    bounds: /视野|当前范围|屏幕/.test(message) ? bounds(map.viewport().extent) : undefined,
  }
}

async function travel(
  destination: ReturnType<typeof map.viewport>,
  cancel: AbortSignal,
  active: () => boolean,
) {
  player.cancel()
  clearTimeout(timer)
  resume = false
  timeline.stop()
  const state = mapKey(false)
  const completed = await map.fly(destination, cancel)
  if (!completed || cancel.aborted || !active() || !state || state !== mapKey(false)) {
    if (!map.moving()) schedule()
    return false
  }
  clearTimeout(timer)
  return true
}

export async function locate(target: Target, box: number[], signal: AbortSignal, active: () => boolean) {
  if (!mapKey() || !scene) throw Error('请等待地图就绪')
  const old = {
    view: map.viewport(),
    pin: map.point(),
    dataset: catalog.find()!,
    source,
    mode: ui.mode,
    forecast: ui.forecast,
    base: ui.base,
    stamp: frameTime(),
    depth: timeline.depth,
    playing: timeline.playing,
    colors: layers.preferences(),
    tab: point.tab,
    options: ui.options,
    management: ui.management,
  }
  if (old.playing) timeline.stop()
  const before = mapKey()
  function checkCurrent() {
    signal.throwIfAborted()
    if (before !== mapKey() || !active()) throw Error('视图已变化，请手动定位')
  }
  try {
    return await prepare()
  } catch (err) {
    if (old.playing && before === mapKey()) timeline.seek(timeline.index, true)
    throw err
  }

  async function prepare() {
    if (!scene) throw Error('请等待地图就绪')
    const inspect = target.type === 'inspect_point'
    const view = map.target(box, inspect)
    let data
    if (inspect) {
      if (map.isLand(target.center)) throw Error('格点位于陆地')
      const { resolvePoint } = await import('./data/assistantFrame')
      checkCurrent()
      data = await resolvePoint(target, catalog.directory, old.source, old.forecast, signal)
      checkCurrent()
    }
    const meta = data?.meta ?? scene.left.metadata
    const depth = data?.depth ?? timeline.depth
    const field = await new TileLoader().load(meta, depth, view, signal, false, scene.left)
    checkCurrent()
    if (field.depthIndex < 0 || !field.tiles.size) throw Error('当前层没有可用数据')
    function restore() {
      revision++
      catalog.dataset = old.dataset.dataset_id
      source = old.source
      ui.mode = old.mode
      ui.forecast = old.forecast
      ui.modes = availableModes()
      ui.base = old.base
      point.tab = old.tab
      ui.management = old.management
      ui.options = old.options
      layers.resetColors(old.dataset, { ...old.colors, colorDataset: old.dataset.dataset_id })
      map.place(old.view, old.pin)
      placed = camera()
      restart(old.stamp, old.depth, undefined, old.playing)
    }
    if (!(await travel(view, signal, active))) throw Error('定位已取消')
    try {
      revision++
      if (inspect && data) {
        const { dataset, selected } = data
        catalog.dataset = dataset.dataset_id
        source = data.source
        ui.base = target.day
        ui.forecast = selected
        ui.modes = availableModes()
        ui.mode = target.forecast_id ? 'forecast' : selected ? 'combined' : 'source'
        if (old.dataset.dataset_id !== dataset.dataset_id) layers.resetColors(dataset)
        point.tab = 'time'
        ui.management = false
        ui.options = false
      }
      map.place(view, inspect ? target.center : undefined)
      placed = camera()
      if (inspect) restart(meta.selected_time, depth, field)
      else timeline.present(timeline.index, field)
    } catch (e) {
      restore()
      throw e
    }
    const applied = mapKey()
    return async (cancel: AbortSignal) => {
      if (!applied || applied !== mapKey() || !(await travel(old.view, cancel, active))) return false
      restore()
      return true
    }
  }
}
