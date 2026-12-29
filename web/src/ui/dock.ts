import { element as el } from './dom'
import { providers } from './format'
import type { Forecast, Provider } from '../data/types'
import type { Sequence, Timeline } from '../data/timeline'
import { useControls } from '../stores/controls'

export const providerChoices = (forecasts: Forecast[]) =>
  (Object.keys(providers) as Provider[]).filter((p) => forecasts.some((f) => f.provider === p))
export const pos = (i: number, n: number) => (100 * i) / Math.max(1, n - 1) + '%'
export function dateLabels(times: string[], width: number) {
  const pitch = width / Math.max(1, times.length - 1)
  // Rotate the label only. Tick marks stay aligned with the original data frames.
  const compact = pitch < 21
  return {
    compact,
    tilted: pitch >= 14 && pitch < 37,
    stagger: pitch < 14,
    labels: times.map((t) => (compact ? t.slice(8, 10) : t.slice(5, 10).replace('-', '/'))),
  }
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
  function playback(state: { playing?: boolean; loop?: boolean; speed?: number }) {
    const ui = useControls()
    if (state.speed !== undefined) {
      ui.speed = String(state.speed)
      timeline.speed = state.speed
    }
    if (state.loop !== undefined && state.loop !== timeline.loop) {
      ui.loop = timeline.loop = state.loop
      if (!timeline.loop && timeline.playing && timeline.index === timeline.seq.times.length - 1)
        seek(timeline.index)
    }
    if (state.playing === undefined || state.playing === timeline.playing) return
    if (state.playing && timeline.seq.times.length < 2) return
    const i = timeline.index
    seek(state.playing && (i < 0 || i >= timeline.seq.times.length - 1) ? 0 : i, state.playing)
  }
  return {
    playback,
    cancel,
    seek,
    scrub,
    commit(i: number) {
      if (i !== scrubbed) seek(i)
      cancel()
    },
    toggle() {
      playback({ playing: !timeline.playing })
    },
    loop() {
      playback({ loop: !timeline.loop })
    },
    speed(value: string) {
      playback({ speed: Number(value) })
    },
  }
}
