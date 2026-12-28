import { defineStore } from 'pinia'
import { ref, shallowRef, watch } from 'vue'
import type { Dataset } from '../data/types'
import { styles } from './format'
import { colorScale, tables, type Scale } from '../palette'
import type { Preferences } from '../data/preferences'

export const useLayers = defineStore('layers', () => {
  const smooth = ref(true),
    lines = ref(true),
    names = ref(true),
    contours = ref(true)
  const palette = ref('thermal'),
    steps = ref('256'),
    opacity = ref(100)
  const low = ref<number | string>(-2),
    high = ref<number | string>(35)
  const scale = shallowRef<Scale>()
  const gradients = shallowRef<Record<string, string>>({})
  const error = ref('')
  function update() {
    if (low.value === '' || high.value === '' || Number(low.value) >= Number(high.value)) {
      error.value = '最大值必须大于最小值'
      return
    }
    error.value = ''
    scale.value = colorScale(
      palette.value,
      Number(low.value),
      Number(high.value),
      Number(steps.value),
      100 - opacity.value,
    )
  }
  function initialize(prefs: Preferences, changed: () => void) {
    gradients.value = Object.fromEntries(
      [...tables.keys()].map((k) => [k, colorScale(k, 0, 1, 32, 0).gradient]),
    )
    smooth.value = prefs.smooth ?? true
    lines.value = prefs.lines ?? true
    names.value = prefs.names ?? true
    contours.value = prefs.contours ?? true
    if (['256', '6', '12', '24'].includes(prefs.steps!)) steps.value = prefs.steps!
    const alpha = Number(prefs.opacity ?? 0)
    opacity.value = Number.isFinite(alpha) ? Math.min(100, Math.max(0, 100 - alpha)) : 100
    update()
    const stopColors = watch([palette, low, high, steps, opacity], update)
    const stopDraw = watch([scale, smooth, lines, names, contours], changed)
    return () => {
      stopColors()
      stopDraw()
    }
  }
  function resetColors(ds: Dataset, prefs?: Preferences) {
    const style = styles[ds.variable] ?? { palette: 'gray', range: [0, 1] }
    const keep = prefs && (prefs.colorDataset ?? 'global-salinity') === ds.dataset_id
    const valid =
      keep &&
      Number.isFinite(prefs.minimum) &&
      Number.isFinite(prefs.maximum) &&
      prefs.maximum! > prefs.minimum!
    palette.value = keep && tables.has(prefs.cmoceanPalette!) ? prefs.cmoceanPalette! : style.palette
    low.value = valid ? prefs.minimum! : style.range[0]
    high.value = valid ? prefs.maximum! : style.range[1]
  }
  const current = () => ({
    scale: scale.value!,
    smooth: smooth.value,
    lines: lines.value,
    names: names.value,
    contours: contours.value,
  })
  const preferences = () => ({
    cmoceanPalette: palette.value,
    smooth: smooth.value,
    names: names.value,
    contours: contours.value,
    lines: lines.value,
    minimum: scale.value?.minimum,
    maximum: scale.value?.maximum,
    steps: steps.value,
    opacity: String(100 - opacity.value),
  })
  return {
    initialize,
    resetColors,
    current,
    preferences,
    scale,
    gradients,
    lines,
    names,
    contours,
    smooth,
    palette,
    steps,
    opacity,
    low,
    high,
    error,
  }
})
