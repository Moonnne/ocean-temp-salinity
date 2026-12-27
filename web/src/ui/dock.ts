import { element as el } from './dom'
import { providers } from './format'
import type { Forecast, Provider } from '../data/types'
import type { Sequence, Timeline } from '../data/timeline'
import { useControls } from '../stores/controls'

export const providerChoices = (forecasts: Forecast[]) =>
  (Object.keys(providers) as Provider[]).filter((p) => forecasts.some((f) => f.provider === p))
export const pos = (i: number, n: number) => (100 * i) / Math.max(1, n - 1) + '%'
export function marks(n: number, stride: number) {
  const visible: number[] = []
  for (let i = 0; i < n; i += stride) {
    if (n - 1 - i < stride && i !== n - 1 && i !== 0) break
    visible.push(i)
  }
  if (n > 1 && (n - 1) % stride) visible.push(n - 1)
  return visible
}
export function setTime(seq: Sequence, i: number, weight: number) {
  const ui = useControls()
  const t = Date.parse(seq.times[i])
  const time = new Date(weight ? t + (Date.parse(seq.times[i + 1]) - t) * weight : t).toISOString()
  ui.clock = time.slice(5, 16).replace('T', ' ') + ' UTC'
  ui.kind = weight ? '插值' : i >= seq.split ? '预报' : '源场'
  ui.index = i
  // Only the cursor advances between samples. Scrubbing always selects a real frame.
  el('track').style.setProperty('--pos', pos(i + weight, seq.times.length))
}
export function transport(timeline: Timeline, cancelPending: () => void) {
  let timer = 0,
    scrubbed = -1
  function cancel() {
    clearTimeout(timer)
    scrubbed = -1
  }
  function seek(i: number, autoplay = false) {
    if (useControls().busy || i < 0 || i >= timeline.seq.times.length) return
    clearTimeout(timer)
    cancelPending()
    timeline.seek(i, autoplay)
  }
  function scrub(i: number) {
    if (useControls().busy) return
    timeline.stop()
    cancel()
    cancelPending()
    setTime(timeline.seq, i, 0)
    timer = window.setTimeout(() => {
      scrubbed = i
      seek(i)
    }, 85)
  }
  return {
    cancel,
    seek,
    scrub,
    commit(i: number) {
      if (i !== scrubbed) seek(i)
      cancel()
    },
    toggle() {
      const i = timeline.index
      if (timeline.playing) seek(i)
      else seek(i < 0 || i >= timeline.seq.times.length - 1 ? 0 : i, true)
    },
    loop() {
      useControls().loop = timeline.loop = !timeline.loop
      if (!timeline.loop && timeline.playing && timeline.index === timeline.seq.times.length - 1)
        seek(timeline.index)
    },
    speed(value: string) {
      useControls().speed = value
      timeline.speed = Number(value)
    },
  }
}
