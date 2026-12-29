import { globeView } from '../map/projection'
import * as api from './api'
import type { Forecast, Frame, Meta, Mode, Scene } from './types'
import { TileLoader } from '../map/tiles'
import type { Viewport } from '../map/tiles'

export type Sequence = { times: string[]; split: number; forecast?: Forecast }
export function sequence(
  source: Meta | undefined,
  forecast: Forecast | undefined,
  mode: Mode,
  base?: string,
): Sequence {
  const past = mode === 'forecast' ? [] : (source?.times ?? [])
  const last = past.at(-1)?.slice(0, 10) ?? ''
  const future = mode === 'source' ? [] : (forecast?.times.filter((t) => t.slice(0, 10) > last) ?? [])
  const center = Date.parse(base ?? '')
  const inside = (stamp: string) => !base || Math.abs(Date.parse(stamp.slice(0, 10)) - center) <= 7 * 86400000
  const visible = past.filter(inside)
  return { times: [...visible, ...future.filter(inside)], split: visible.length, forecast }
}
export function dailyTime(times: string[], day: string) {
  const stamps = times.filter((t) => t.slice(0, 10) === day)
  return stamps.length === 1 ? stamps[0] : stamps.find((t) => t.endsWith('T00:00:00Z'))
}
export function playbackWindow(
  source: Meta | undefined,
  forecast: Forecast | undefined,
  mode: Mode,
  baseDate: string,
  wanted?: string,
) {
  const all = sequence(source, forecast, mode).times
  let seq = sequence(source, forecast, mode, baseDate)
  // Offline archives can lie completely outside today's window.
  if (!seq.times.length && all.length) {
    const gap = (time: string) => Math.abs(Date.parse(time.slice(0, 10)) - Date.parse(baseDate))
    const nearest = all.reduce((a, b) => (gap(a) <= gap(b) ? a : b))
    baseDate = nearest.slice(0, 10)
    seq = sequence(source, forecast, mode, baseDate)
  }
  const first = all[0]?.slice(0, 10) ?? baseDate,
    last = all.at(-1)?.slice(0, 10) ?? baseDate
  const min = first < baseDate ? first : baseDate
  const max = last > baseDate ? last : baseDate
  let index = seq.times.indexOf(wanted ?? '')
  if (index < 0 && seq.times.length) {
    const target = Date.parse(wanted ?? baseDate)
    const distance = (i: number) => Math.abs(Date.parse(seq.times[i]) - target)
    index = 0
    for (let i = 1; i < seq.times.length; i++) if (distance(i) < distance(index)) index = i
  }
  return { seq, index, baseDate, min, max }
}

export function interpolationIssue(left: Frame, right: Frame) {
  const a = left.metadata,
    b = right.metadata
  if (Date.parse(b.selected_time) - Date.parse(a.selected_time) !== 86400000) return '跨缺日，保留起始帧'
  if (a.units !== b.units) return '单位不同，保留起始帧'
  if (left.depthIndex < 0 || right.depthIndex < 0) return '所选深度缺层'
  if (a.grid_id !== b.grid_id || a.block_size !== b.block_size || left.factor !== right.factor)
    return '采样网格不同，保留起始帧'
  if (Math.abs(a.depths_m[left.depthIndex] - b.depths_m[right.depthIndex]) > 0.0001)
    return '层深不同，保留起始帧'
  return ''
}
export class Timeline {
  private controller?: AbortController
  private clock = 0
  private cache = new Map<number, Frame>()
  private flatLoader = new TileLoader()
  private globeLoader = new TileLoader()
  private loader(view: Viewport) {
    return view === globeView ? this.globeLoader : this.flatLoader
  }
  private meta?: Meta
  private displayed?: Frame
  private viewKey = ''
  playing = false
  loop = false
  speed = 1
  index = 0
  depth = 0
  dataset = ''
  seq: Sequence = { times: [], split: 0 }
  constructor(
    private view: () => Viewport,
    private show: (s: Scene | undefined, index: number, note?: string) => void,
    private status: (s: string, ready?: number, total?: number) => void,
    private toggle: (active: boolean) => void,
  ) {}
  configure(dataset: string, seq: Sequence, source: Meta | undefined, depth: number) {
    this.stop()
    this.seq = seq
    this.dataset = dataset
    this.depth = depth
    this.meta = source
    this.cache.clear()
    this.displayed = undefined
  }
  matches(index: number, meta: Meta) {
    const { times, split, forecast } = this.seq
    const run = index >= split ? forecast : undefined
    return (
      meta.dataset_id === this.dataset &&
      meta.selected_time === times[index] &&
      meta.forecast_id === run?.forecast_id &&
      (!run || meta.version === run.versions[times[index]])
    )
  }
  // A seek may have updated the index while its old frame is still on screen.
  async prepare(view: Viewport, signal: AbortSignal) {
    const meta = await this.metadata(this.index, signal)
    signal.throwIfAborted()
    return this.loader(view).load(meta, this.depth, view, signal, false, this.displayed)
  }
  present(index: number, field: Frame) {
    if (!this.matches(index, field.metadata)) {
      this.seek(index)
      return
    }
    this.stop()
    this.index = index
    this.displayed = field
    this.meta = field.metadata
    const view = this.view()
    this.viewKey = [view.resolution, ...view.extent].join('/')
    this.cache.clear()
    this.cache.set(index, field)
    this.show({ left: field, weight: 0 }, index)
    this.status('')
  }
  stop() {
    this.controller?.abort()
    cancelAnimationFrame(this.clock)
    this.playing = false
    this.toggle(false)
  }
  reload() {
    if (this.index >= 0) this.seek(this.index, this.playing)
  }
  private async metadata(i: number, signal: AbortSignal) {
    const { times, split, forecast } = this.seq,
      time = times[i],
      b = i >= split ? forecast : undefined
    const m = this.meta
    if (m && this.matches(i, m)) return m
    const p = new URLSearchParams({ time })
    if (m?.grid_id) p.set('include_grid', 'false')
    if (b) p.set('forecast_id', b.forecast_id)
    let result = await api.metadata(this.dataset, p, signal)
    signal.throwIfAborted()
    if (!result.longitude_edges) {
      if (m && m.grid_id === result.grid_id) {
        result.longitude_edges = m.longitude_edges
        result.latitude_edges = m.latitude_edges
      } else {
        p.delete('include_grid')
        result = await api.metadata(this.dataset, p, signal)
      }
    }
    if (b && result.version !== b.versions[time]) throw Error('预报已更新，请刷新目录')
    return result
  }
  seek(index: number, autoplay = false) {
    this.stop()
    this.index = index
    if (index < 0) {
      this.show(undefined, index, '所选来源缺少该时次')
      return
    }
    this.playing = autoplay
    this.toggle(autoplay)
    const controller = (this.controller = new AbortController()),
      signal = controller.signal
    const view = this.view(),
      { times } = this.seq
    const key = [view.resolution, ...view.extent].join('/')
    if (this.viewKey !== key) {
      this.cache.clear()
      this.viewKey = key
    }
    for (const [i, frame] of this.cache) {
      if (autoplay ? frame.factor === 1 && frame.tiles.size > 32 : frame.preview) this.cache.delete(i)
    }
    const load = async (i: number) => {
      const cached = this.cache.get(i)
      if (cached) return cached
      const m = await this.metadata(i, signal)
      signal.throwIfAborted()
      if (!Number.isFinite(this.depth)) this.depth = m.depths_m[0]
      const field = await this.loader(view).load(
        m,
        this.depth,
        view,
        signal,
        autoplay,
        this.displayed,
        (ready, total) => {
          if (i === this.index && ready < total) this.status('正在加载地图…', ready, total)
        },
      )
      signal.throwIfAborted()
      this.cache.set(i, field)
      while (this.cache.size > 3) this.cache.delete(this.cache.keys().next().value!)
      return field
    }
    const failed = (e: Error) => {
      if (signal.aborted) return
      this.stop()
      this.cache.clear()
      this.displayed = undefined
      this.status('')
      this.show(undefined, this.index, e.message)
    }
    const segment = async (i: number, prefetched?: Promise<Frame>) => {
      this.index = i
      this.status('正在读取温盐场…')
      const left = await load(i)
      signal.throwIfAborted()
      this.displayed = left
      this.meta = left.metadata
      this.show({ left, weight: 0 }, i)
      this.status('')
      if (!autoplay || i === times.length - 1) {
        if (autoplay && this.loop && times.length > 1) {
          // Never interpolate across the boundary between the last and first frame.
          const timer = setTimeout(() => this.seek(0, true), 1500 / this.speed)
          signal.addEventListener('abort', () => clearTimeout(timer), { once: true })
        } else if (autoplay && left.preview) this.seek(i)
        else this.stop()
        return
      }
      const right = await (prefetched ?? load(i + 1))
      signal.throwIfAborted()
      const next = i + 2 < times.length ? load(i + 2) : undefined
      next?.catch(() => {})
      const reason = interpolationIssue(left, right)
      // At most 60 draws/s even on 144/240 Hz displays. Keep elapsed time, not frame count.
      let last = performance.now(),
        fraction = 0,
        painted = -Infinity,
        held = false
      const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
      const tick = (now: number) => {
        if (signal.aborted) return
        fraction += (Math.max(0, Math.min(now - last, 100)) * this.speed) / 1500
        last = now
        if (fraction >= 1) segment(i + 1, next).catch(failed)
        else {
          if (now - painted >= 1000 / 60 - 1) {
            painted = now
            if (!reason && !reduced) this.show({ left, right, weight: fraction }, i)
            else if (!held) {
              this.show({ left, weight: 0 }, i, reason)
              held = true
            }
          }
          this.clock = requestAnimationFrame(tick)
        }
      }
      this.clock = requestAnimationFrame(tick)
    }
    return segment(index).catch(failed)
  }
}
