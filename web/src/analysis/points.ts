import { computed, ref, shallowRef, onScopeDispose } from 'vue'
import { defineStore } from 'pinia'
import * as api from '../data/api'
import type { Forecast, Meta, Series, Scene } from '../data/types'
import { styles, locationLabel } from '../ui/format'
import { alignSeries, frameSample } from './series'
import { profileAt, type Profile } from './profileData'
import { downloadSeries, downloadProfile } from './csv'
import { toast } from '../ui/display'

export const usePoint = defineStore('point', () => {
  const tab = ref<'time' | 'profile'>('time')
  const variable = ref(''),
    depthM = ref(0),
    info = ref('')
  const series = shallowRef<Series>(),
    profile = shallowRef<Profile>()
  const aligned = computed(() => series.value && alignSeries(series.value))
  const label = computed(() => styles[variable.value]?.label ?? variable.value)
  const icon = computed(() => styles[variable.value]?.icon ?? 'layers')
  const hidden = ref(new Set<string>())
  // Playback owns the grid buffers. Only reference timestamps enter the analysis view.
  type Stamp = Pick<Meta, 'selected_time' | 'forecast_id'>
  const frame = shallowRef<{ left: Stamp; right?: Stamp; weight: number }>()
  const day = computed(() => frame.value?.left.selected_time.slice(0, 10) ?? '')
  const sample = computed(() => {
    const f = frame.value
    if (!f || !aligned.value) return
    const value = frameSample(aligned.value, f.left, f.right, f.weight)
    const source =
      f.right && f.weight && f.left.forecast_id !== f.right.forecast_id
        ? '源场 → 预报'
        : f.left.forecast_id
          ? '预报'
          : '源场'
    return { ...value, source, estimated: f.weight > 0 && value.value !== null, weight: f.weight }
  })
  function follow(scene?: Scene) {
    const stamp = ({ selected_time, forecast_id }: Meta) => ({ selected_time, forecast_id })
    frame.value = scene
      ? {
          left: stamp(scene.left.metadata),
          right: scene.right && stamp(scene.right.metadata),
          weight: scene.weight,
        }
      : undefined
  }
  let active: AbortController | undefined,
    activeKey = ''
  let lastSeries: { key: string; value: Series } | undefined
  let current: Parameters<typeof load> | undefined
  function clear() {
    active?.abort()
    activeKey = ''
    lastSeries = undefined
    current = undefined
    series.value = profile.value = undefined
    variable.value = ''
  }
  onScopeDispose(clear)
  function switchTab(next: typeof tab.value) {
    if (tab.value === next || !current) return
    tab.value = next
    void load(...current)
  }
  function download() {
    if (profile.value) downloadProfile(profile.value)
    else if (series.value) downloadSeries(series.value)
  }
  async function load(meta: Meta, depth: number, location: number[], baseDate: string, forecast?: Forecast) {
    const key = [
      tab.value,
      meta.dataset_id,
      baseDate,
      tab.value === 'profile' ? meta.version + meta.selected_time : '',
      forecast?.forecast_id,
      depth,
      ...location,
    ].join('/')
    current = [meta, depth, location, baseDate, forecast]
    if (key === activeKey) return
    activeKey = key
    active?.abort()
    const controller = (active = new AbortController())
    const params = new URLSearchParams({
      dataset_id: meta.dataset_id,
      base_date: baseDate,
      longitude: String(location[0]),
      latitude: String(location[1]),
      depth_m: String(depth),
    })
    if (forecast) params.set('forecast_id', forecast.forecast_id)

    series.value = profile.value = undefined
    variable.value = meta.variable
    depthM.value = depth
    info.value = '正在查询选中格点…'
    try {
      if (tab.value === 'profile') {
        const result = await profileAt(meta, location, controller.signal)
        if (controller.signal.aborted) return
        profile.value = result
        info.value = locationLabel(result.center) + ' · ' + result.values.length + ' 层'
        return
      }
      const seriesKey = params.toString()
      const data =
        lastSeries?.key === seriesKey ? lastSeries.value : await api.point(params, controller.signal)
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

      series.value = data
      info.value = locationLabel(data.cell.center) + ' · ' + data.depth_m.toFixed(3) + ' m'
    } catch (e) {
      if (controller.signal.aborted) return
      activeKey = ''
      controller.abort()
      info.value = '格点数据暂不可用'
      toast((e as Error).message)
    }
  }
  return {
    tab,
    depthM,
    info,
    series,
    profile,
    aligned,
    icon,
    label,
    sample,
    day,
    hidden,
    follow,
    clear,
    load,
    switchTab,
    download,
  }
})
