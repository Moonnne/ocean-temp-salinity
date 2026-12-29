import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import type { Forecast, Mode } from '../data/types'
import type { Sequence } from '../data/timeline'
import { methodLabel, utcDay } from '../ui/format'
import { useCatalog } from './catalog'

export const useControls = defineStore('controls', () => {
  const catalog = useCatalog()
  const modes = shallowRef<[Mode, string][]>([])
  const mode = ref<Mode>('source')
  const forecast = shallowRef<Forecast>()
  const methods = computed(() => {
    const provider = forecast.value?.provider
    if (!provider) return []
    return [...new Set(catalog.forecasts.filter((f) => f.provider === provider).map((f) => f.method))].map(
      (id) => ({ id, label: methodLabel(provider, id) }),
    )
  })
  const seq = shallowRef<Sequence>({ times: [], split: 0 })
  const coverage = computed(() => {
    const { times, split } = seq.value
    const future = times.length - split
    return [
      split ? '源场 ' + split + ' 帧' : '',
      mode.value === 'source' ? (catalog.forecasts.length ? '' : '暂无已发布预报') : '预报 ' + future + ' 帧',
      mode.value === 'combined' && !future ? '切换至仅预报可查看重叠日期' : '',
    ]
      .filter(Boolean)
      .join(' · ')
  })
  return {
    mode,
    globe: ref(false),
    spin: ref(true),
    velocity: ref(1),
    westward: ref(false),
    modes,
    forecast,
    methods,
    seq,
    coverage,
    base: ref(utcDay()),
    min: ref(''),
    max: ref(''),
    index: ref(-1),
    clock: ref('—'),
    kind: ref('缺测'),
    playing: ref(false),
    loop: ref(false),
    speed: ref('1'),
    busy: ref(true),
    retry: ref(false),
    empty: ref(false),
    bootMessage: ref(''),
    gridInfo: ref(''),
    rawTitle: ref('显示格点'),
    variable: ref(''),
    unit: ref(''),
    dockClosed: ref(false),
    management: ref(false),
    options: ref(true),
    hint: ref(''),
    depths: shallowRef<number[]>([]),
    depthIndex: ref(-1),
    wanted: ref(0),
    depthReady: ref(false),
  }
})
