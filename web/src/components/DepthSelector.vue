<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useElementSize } from '@vueuse/core'
import { useControls } from '../stores/controls'
import { chooseDepth, toggleDepth } from '../app'
import AppIcon from './common/AppIcon.vue'
const ui = useControls()
const track = ref<HTMLElement>()
const { height } = useElementSize(track)
const drag = ref<number>()
watch(
  () => [ui.depths, ui.depthReady],
  () => {
    drag.value = undefined
  },
)
const current = computed(() => drag.value ?? ui.depthIndex)
const label = (z: number) => (z < 10 ? z.toFixed(1) : String(Math.round(z)))
const positions = computed(() => {
  const values = ui.depths,
    last = values.at(-1) ?? 1
  return values.map((v, i) =>
    values.length === 1
      ? 0
      : 100 * ((0.7 * i) / (values.length - 1) + (0.3 * (v - values[0])) / Math.max(1, last - values[0])),
  )
})
const labels = computed(() => {
  let last = -Infinity
  return positions.value.map((pos, i) => {
    const y = (pos * height.value) / 100
    const visible =
      current.value === i ||
      (y - last >= 23 &&
        (current.value < 0 || Math.abs(y - (positions.value[current.value] * height.value) / 100) >= 23))
    if (visible) last = y
    return visible
  })
})
function move(e: PointerEvent) {
  if (!track.value?.hasPointerCapture(e.pointerId) || !ui.depthReady) return
  const box = track.value.getBoundingClientRect(),
    target = (100 * (e.clientY - box.top)) / box.height
  drag.value = positions.value.reduce(
    (best, p, j) => (Math.abs(p - target) < Math.abs(positions.value[best] - target) ? j : best),
    0,
  )
}
function begin(e: PointerEvent) {
  if (e.button !== 0 || !track.value || !ui.depthReady) return
  track.value.setPointerCapture(e.pointerId)
  track.value.focus()
  move(e)
}
function commit() {
  if (drag.value !== undefined) chooseDepth(drag.value)
  drag.value = undefined
}
function key(e: KeyboardEvent) {
  const end = ui.depths.length - 1
  const keys: Record<string, number> = {
    ArrowDown: current.value + 1,
    ArrowUp: current.value - 1,
    Home: 0,
    End: end,
  }
  if (!Object.hasOwn(keys, e.key)) return
  e.preventDefault()
  chooseDepth(Math.max(0, Math.min(end, keys[e.key])))
}
</script>
<template>
  <section
    id="rail"
    aria-label="深度"
    :hidden="!ui.depths.length"
    :inert="!ui.depthReady"
    :class="{ missing: current < 0 }"
  >
    <div class="depthShell glass">
      <button
        id="depthToggle"
        aria-controls="depthPanel"
        :aria-expanded="!ui.depthClosed"
        @click="toggleDepth"
        :aria-label="ui.depthClosed ? '展开深度条' : '收起深度条'"
        :title="ui.depthClosed ? '展开深度条' : '收起深度条'"
      >
        <AppIcon name="layers" /><AppIcon name="down" />
      </button>
      <div id="depthPanel" :inert="ui.depthClosed">
        <label
          >深度 (m)<select
            id="depth"
            title="选择深度"
            aria-label="深度（米）"
            :value="ui.depthIndex"
            :disabled="!ui.depthReady"
            @change="chooseDepth(Number(($event.target as HTMLSelectElement).value))"
          >
            <option v-for="(z, i) in ui.depths" :key="z" :value="i">{{ z.toFixed(3) }} m</option>
            <option v-if="ui.depthIndex < 0" disabled value="-1">{{ ui.wanted.toFixed(3) }} m · 缺层</option>
          </select></label
        >
        <div
          id="depthTrack"
          ref="track"
          role="slider"
          aria-label="水深（米）"
          aria-orientation="vertical"
          tabindex="0"
          title="拖动换层"
          :class="{ single: ui.depths.length === 1 }"
          aria-valuemin="0"
          :aria-valuemax="Math.max(0, ui.depths.length - 1)"
          :aria-valuenow="Math.max(0, current)"
          :aria-valuetext="ui.depths[current] === undefined ? '缺层' : label(ui.depths[current]) + ' m'"
          :style="{ '--progress': (positions[current] ?? 0) + '%' }"
          @pointerdown="begin"
          @pointermove="move"
          @pointercancel="drag = undefined"
          @lostpointercapture="commit"
          @keydown="key"
        >
          <span
            v-for="(z, i) in ui.depths"
            :key="z"
            :title="z.toFixed(3) + ' m'"
            :style="{ top: positions[i] + '%' }"
            :class="{ currentDepth: i === current, labelled: labels[i] }"
            >{{ label(z) }}</span
          >
        </div>
      </div>
    </div>
  </section>
</template>
