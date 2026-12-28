<script setup lang="ts">
import { useControls } from '../../stores/controls'
import { computed, ref, nextTick, watch } from 'vue'
import { useElementSize, useEventListener } from '@vueuse/core'
import { marks, pos } from '../../ui/dock'
import { player } from '../../app'

const ui = useControls()
const props = defineProps<{ toggle?: HTMLElement }>()
const track = ref<HTMLElement>(),
  tip = ref<HTMLElement>()
const count = computed(() => ui.seq.times.length)
const { width } = useElementSize(track)
const stride = computed(() =>
  Math.max(
    1,
    Math.ceil(
      ((count.value - 1) * (track.value ? parseFloat(getComputedStyle(track.value).fontSize) : 14) * 3.8) /
        Math.max(width.value, 1),
    ),
  ),
)
const ticks = computed(() => marks(count.value, stride.value))
const marker = computed(() => ui.seq.times.findIndex((t) => t.slice(0, 10) === ui.base))
const forecast = computed(() => ui.index >= ui.seq.split)
const stamp = (i: number) => ui.seq.times[i]?.slice(0, 16).replace('T', ' ') + ' UTC'
const hover = ref(-1)
watch(() => ui.dockClosed, dismiss)
function dismiss() {
  hover.value = -1
}
watch(() => ui.seq, dismiss)
useEventListener(window, 'resize', dismiss)
async function preview(e: PointerEvent) {
  const n = count.value - 1
  if (n < 1 || !track.value) return
  const rect = track.value.getBoundingClientRect()
  hover.value = Math.max(0, Math.min(n, Math.round(((e.clientX - rect.left) * n) / rect.width)))
  await nextTick()
  if (!tip.value || !props.toggle || hover.value < 0) return
  const area = track.value.closest('.map-space')!.getBoundingClientRect()
  const inset = tip.value.offsetWidth / 2 + 6
  tip.value.style.left =
    Math.max(area.left + inset, Math.min(area.right - inset, rect.left + (hover.value / n) * rect.width)) +
    'px'
  tip.value.style.top =
    Math.min(rect.top - 46, props.toggle.getBoundingClientRect().top - 6) - tip.value.offsetHeight + 'px'
}
</script>
<template>
  <section class="timeline" aria-label="时间轴">
    <div
      id="track"
      ref="track"
      :style="{ '--split': ui.seq.split === count ? '100%' : pos(Math.max(0, ui.seq.split - 1), count) }"
    >
      <div id="past"></div>
      <div id="future"></div>
      <div id="ruler" :style="{ backgroundSize: (25 * stride) / Math.max(1, count - 1) + '% 100%' }"></div>
      <div id="marks">
        <span
          v-for="i in ticks"
          :data-index="i"
          :key="i"
          :class="{ selected: i === ui.index }"
          :style="{ left: pos(i, count) }"
          >{{ ui.seq.times[i].slice(5, 10).replace('-', '/') }}</span
        >
      </div>
      <span id="baseMark" :hidden="marker < 0" :style="{ left: pos(marker, count) }">基准日</span
      ><span id="thumb"></span>
    </div>
    <input
      id="timeline"
      title="拖动切换日期"
      type="range"
      min="0"
      :max="Math.max(0, count - 1)"
      step="1"
      :value="Math.max(0, ui.index)"
      :disabled="count < 2"
      aria-label="时间轴 UTC"
      :aria-valuetext="ui.index < 0 ? '缺测' : stamp(ui.index) + ' · ' + (forecast ? '预报' : '源场')"
      @input="player.scrub(($event.target as HTMLInputElement).valueAsNumber)"
      @change="player.commit(($event.target as HTMLInputElement).valueAsNumber)"
      @pointermove="preview"
      @blur="dismiss"
      @pointerleave="dismiss"
      @pointercancel="dismiss"
      @pointerup="$event.pointerType !== 'mouse' && dismiss()"
    />
  </section>
  <Teleport to="body"
    ><span id="timeTip" ref="tip" role="tooltip" :hidden="hover < 0">{{
      hover < 0 ? '' : stamp(hover)
    }}</span>
  </Teleport>
</template>
