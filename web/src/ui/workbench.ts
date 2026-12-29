import { ref, shallowRef } from 'vue'
import type { probe } from '../map/grid'

type Hover = {
  pixel: number[]
  coord: number[]
  land: boolean
  data: ReturnType<typeof probe>
  weight: number
  units: string
  missingLayer: boolean
  outside: boolean
  right: number
  bottom: number
}

export type MapOverlay = ReturnType<typeof useMapOverlay>

// Keep component state local. Do not retain a Scene or its grid buffers here.
export function useMapOverlay() {
  const hover = shallowRef<Hover>()
  const atLimit = ref(false),
    atWorld = ref(false)
  const width = ref(''),
    text = ref('')
  function scaleBar(res: number, lat: number, minRes: number) {
    const km = res * 111.195 * Math.max(0.01, Math.cos((lat * Math.PI) / 180))
    // At the zoom limit aim for 10 km, using shorter distances near the poles.
    const target = Math.min(144 * km, 10 * (res / minRes))
    const mag = 10 ** Math.floor(Math.log10(target)),
      length = mag * ([5, 2, 1].find((n) => mag * n <= target) ?? 1)

    width.value = Math.round(length / km) + 'px'
    text.value = +length.toPrecision(4) + ' km'
  }
  function updateValue(value: number | undefined, weight: number) {
    const current = hover.value
    if (!current?.data || value === undefined) return
    if (current.data.value !== value || current.weight !== weight)
      hover.value = { ...current, weight, data: { ...current.data, value } }
  }
  return { hover, atLimit, atWorld, width, text, scaleBar, updateValue }
}
