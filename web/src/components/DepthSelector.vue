<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui'
import { useControls } from '../stores/controls'
import { chooseDepth } from '../app'
import AppIcon from './common/AppIcon.vue'

const open = ref(false)
const ui = useControls()
const track = ref<HTMLElement>()
const rail = ref<HTMLElement>()
const offset = ref(10)
function alignPanel() {
  const toggle = rail.value
  if (!toggle || !open.value) return
  const dock = document.getElementById('dock')
  const space =
    dock && !ui.dockClosed ? toggle.getBoundingClientRect().top - dock.getBoundingClientRect().top : 0
  offset.value = Math.max(0, space) + 10
}
watch(open, alignPanel, { flush: 'sync' })
useResizeObserver(rail, alignPanel)
const drag = ref<number>()
watch(
  () => [ui.depths, ui.depthReady],
  () => {
    drag.value = undefined
  },
)
const current = computed(() => drag.value ?? ui.depthIndex)
const label = (z: number) => String(Number(z.toFixed(3)))
const depthText = computed(() =>
  current.value < 0 ? '缺层' : label(ui.depths[current.value] ?? ui.wanted) + ' m',
)
watch(
  [track, () => ui.depthIndex],
  () => {
    track.value?.querySelector('.currentDepth')?.scrollIntoView({ block: 'nearest' })
  },
  { flush: 'post' },
)
function move(e: PointerEvent) {
  if (!track.value?.hasPointerCapture(e.pointerId) || !ui.depthReady) return
  const box = track.value.getBoundingClientRect()
  const index = Math.floor(((e.clientY - box.top) / box.height) * ui.depths.length)
  drag.value = Math.min(ui.depths.length - 1, Math.max(0, index))
}
function begin(e: PointerEvent) {
  if (e.button !== 0 || !track.value || !ui.depthReady) return
  track.value.setPointerCapture(e.pointerId)
  track.value.focus({ preventScroll: true })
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
    ref="rail"
    class="glass"
    id="rail"
    aria-label="深度"
    :hidden="!ui.depths.length"
    :inert="!ui.depthReady"
  >
    <PopoverRoot v-model:open="open">
      <PopoverTrigger
        id="depthToggle"
        :disabled="!ui.depthReady"
        :aria-label="'选择深度 · ' + depthText"
        :title="'深度 · ' + ui.wanted.toFixed(3) + ' m'"
      >
        <AppIcon name="layers" /><span>{{ depthText }}</span
        ><AppIcon name="down" />
      </PopoverTrigger>
      <PopoverPortal>
        <PopoverContent
          id="depthPanel"
          aria-label="选择深度"
          side="top"
          align="end"
          :collision-padding="10"
          :side-offset="offset"
          @escape-key-down="$event.stopPropagation()"
        >
          <div
            id="depthTrack"
            ref="track"
            role="slider"
            aria-label="水深（米）"
            aria-orientation="vertical"
            tabindex="0"
            title="拖动换层"
            :aria-disabled="!ui.depthReady"
            aria-valuemin="0"
            :aria-valuemax="Math.max(0, ui.depths.length - 1)"
            :aria-valuenow="Math.max(0, current)"
            :aria-valuetext="ui.depths[current] === undefined ? '缺层' : label(ui.depths[current]) + ' m'"
            @pointerdown="begin"
            @pointermove="move"
            @pointercancel="drag = undefined"
            @lostpointercapture="commit"
            @keydown="key"
          >
            <span v-for="(z, i) in ui.depths" :key="z" :class="{ currentDepth: i === current }"
              >{{ label(z) }} m</span
            >
          </div>
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>
  </section>
</template>
