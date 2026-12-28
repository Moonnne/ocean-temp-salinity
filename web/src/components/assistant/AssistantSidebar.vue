<script setup lang="ts">
import { ref, watch, defineAsyncComponent } from 'vue'
import { useSidebar } from '../../ui/assistant'
import '../../styles/assistant.css'
const AssistantPanel = defineAsyncComponent(() => import('./AssistantPanel.vue'))
const sidebar = useSidebar()
const loaded = ref(false)
const offset = ref(0)
let origin = 0
const resizing = ref(false)
watch(
  () => sidebar.open,
  (value) => {
    if (value) loaded.value = true
  },
  { immediate: true },
)
function begin(e: PointerEvent) {
  if (!e.isPrimary || e.button !== 0) return
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  origin = e.clientX
  resizing.value = true
}
function move(e: PointerEvent) {
  if (!resizing.value || !e.isPrimary) return
  const sign = sidebar.side === 'left' ? 1 : -1
  const target = Math.min(sidebar.max, Math.max(300, sidebar.size + sign * (e.clientX - origin)))
  offset.value = sign * (target - sidebar.size)
}
function end(commit: boolean) {
  if (commit && resizing.value)
    sidebar.resize(sidebar.size + (sidebar.side === 'left' ? 1 : -1) * offset.value)
  resizing.value = false
  offset.value = 0
}
function step(delta: number) {
  sidebar.resize(sidebar.size + (sidebar.side === 'left' ? delta : -delta))
}
</script>
<template>
  <Transition name="sidebar">
    <aside
      v-show="sidebar.open"
      id="assistant"
      :class="{ drawer: sidebar.drawer }"
      :data-side="sidebar.side"
      :style="{ '--sidebar-size': sidebar.size + 'px' }"
      aria-label="智能助手"
      :inert="!sidebar.open"
      @keydown.esc.stop="sidebar.close"
    >
      <div
        v-if="!sidebar.drawer"
        class="splitter"
        :class="{ resizing }"
        tabindex="0"
        role="separator"
        aria-orientation="vertical"
        aria-label="侧栏宽度"
        :aria-valuemin="300"
        :aria-valuemax="sidebar.max"
        :aria-valuenow="sidebar.size"
        :style="{ transform: 'translateX(' + offset + 'px)' }"
        @pointerdown="begin"
        @pointermove="move"
        @pointerup="end(true)"
        @lostpointercapture="end(false)"
        @dblclick="sidebar.resize(360)"
        @keydown.left.prevent="step(-20)"
        @keydown.right.prevent="step(20)"
        @keydown.home.prevent="sidebar.resize(300)"
        @keydown.end.prevent="sidebar.resize(sidebar.max)"
      />
      <AssistantPanel v-if="loaded" :visible="sidebar.open" @close="sidebar.close" />
    </aside>
  </Transition>
</template>
